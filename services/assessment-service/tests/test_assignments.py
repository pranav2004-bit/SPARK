import uuid
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from assessments.models import (
    QuestionPaper, QuestionSet, Question, QuestionOption, BatchAssignment, AssessmentSession,
    StudentSetAllocation, AssessmentResponse, ActivityLog, ResultSummary, RetestReset,
    ACTIVITY_EVENT_TAB_SWITCH,
    ASSIGNMENT_STATUS_SCHEDULED, ASSIGNMENT_STATUS_LIVE, ASSIGNMENT_STATUS_CLOSED,
    SESSION_STATUS_AUTO_SUBMITTED,
)

from .conftest import INSTITUTION_A, INSTITUTION_B, ADMIN_USER_ID, STUDENT_USER_ID


@pytest.fixture
def published_paper(db):
    paper = QuestionPaper.objects.create(
        institution_id=INSTITUTION_A, title="Assign Test Paper",
        created_by=ADMIN_USER_ID,
    )
    qset = QuestionSet.objects.create(paper=paper, label="Set A", order=1)
    q = Question.objects.create(set=qset, question_text="2+2?", marks=1)
    QuestionOption.objects.create(question=q, label="A", text="4", is_correct=True, order=1)
    QuestionOption.objects.create(question=q, label="B", text="5", order=2)
    return paper


@pytest.fixture
def paper_with_empty_set(db):
    paper = QuestionPaper.objects.create(
        institution_id=INSTITUTION_A, title="Empty Set Paper", created_by=ADMIN_USER_ID,
    )
    QuestionSet.objects.create(paper=paper, label="Set A", order=1)
    return paper


@pytest.fixture
def paper_no_sets(db):
    return QuestionPaper.objects.create(
        institution_id=INSTITUTION_A, title="No Sets Paper",
        created_by=ADMIN_USER_ID,
    )


def _payload(paper, **overrides):
    data = {
        "paper": str(paper.id),
        "batch_id": str(uuid.uuid4()),
        "global_start_time": (timezone.now() + timedelta(minutes=5)).isoformat(),
        "global_expire_time": (timezone.now() + timedelta(hours=3)).isoformat(),
        "exam_duration_minutes": 60,
    }
    data.update(overrides)
    return data


# ── Creation ─────────────────────────────────────────────────────────────────

class TestCreateAssignment:
    @patch("assessments.views.fetch_batch_roster", return_value=[])
    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_creates_assignment_scheduled_by_default(self, mock_snap, mock_roster, admin_client, published_paper):
        mock_snap.return_value = 0
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        assert resp.status_code == 201
        body = resp.json()["data"]
        assert body["status"] == ASSIGNMENT_STATUS_SCHEDULED
        assert body["pass_cutoff_percentage"] == 40  # default
        mock_snap.assert_called_once()

    @patch("assessments.views.fetch_batch_roster", return_value=[])
    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_department_sections_defaults_to_empty_list_when_omitted(self, mock_snap, mock_roster, admin_client, published_paper):
        mock_snap.return_value = 0
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        assert resp.status_code == 201
        assert resp.json()["data"]["department_sections"] == []

    @patch("assessments.views.fetch_batch_roster", return_value=[])
    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_department_sections_accepted_and_stored(self, mock_snap, mock_roster, admin_client, published_paper):
        mock_snap.return_value = 0
        payload = _payload(published_paper, department_sections=[
            {"department": "CSE", "sections": ["A", "B"]}, {"department": "CSD", "sections": []},
        ])
        resp = admin_client.post("/api/assessments/admin/assignments/", payload, format="json")
        assert resp.status_code == 201
        assert resp.json()["data"]["department_sections"] == [
            {"department": "CSE", "sections": ["A", "B"]}, {"department": "CSD", "sections": []},
        ]
        assignment = BatchAssignment.objects.get(pk=resp.json()["data"]["id"])
        assert assignment.department_sections == [
            {"department": "CSE", "sections": ["A", "B"]}, {"department": "CSD", "sections": []},
        ]

    def test_department_sections_rejects_non_list(self, admin_client, published_paper):
        payload = _payload(published_paper, department_sections="CSE")  # string, not a list
        resp = admin_client.post("/api/assessments/admin/assignments/", payload, format="json")
        assert resp.status_code == 400

    def test_department_sections_rejects_entry_without_department(self, admin_client, published_paper):
        payload = _payload(published_paper, department_sections=[{"sections": ["A"]}])
        resp = admin_client.post("/api/assessments/admin/assignments/", payload, format="json")
        assert resp.status_code == 400

    def test_department_sections_rejects_non_string_section(self, admin_client, published_paper):
        payload = _payload(published_paper, department_sections=[{"department": "CSE", "sections": [123]}])
        resp = admin_client.post("/api/assessments/admin/assignments/", payload, format="json")
        assert resp.status_code == 400

    @patch("assessments.views.fetch_batch_roster", return_value=[])
    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_roster_failure_rolls_back_whole_assignment(self, mock_snap, mock_roster, admin_client, published_paper):
        mock_snap.side_effect = RuntimeError("user-service unreachable")
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        assert resp.status_code == 502
        assert BatchAssignment.objects.filter(paper=published_paper).count() == 0

    def test_paper_with_no_sets_rejected(self, admin_client, paper_no_sets):
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(paper_no_sets), format="json")
        assert resp.status_code == 400

    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_expire_before_start_rejected(self, mock_snap, admin_client, published_paper):
        now = timezone.now()
        payload = _payload(
            published_paper,
            global_start_time=(now + timedelta(hours=2)).isoformat(),
            global_expire_time=(now + timedelta(hours=1)).isoformat(),
        )
        resp = admin_client.post("/api/assessments/admin/assignments/", payload, format="json")
        assert resp.status_code == 400
        mock_snap.assert_not_called()

    # global_start_time became mandatory 2026-11-12 (user decision) — every
    # assignment now declares its own start time, which the auto-start sweep
    # (sweep_scheduled_assignments_to_live, tasks.py) reads unconditionally.
    def test_missing_start_time_rejected(self, admin_client, published_paper):
        payload = _payload(published_paper)
        del payload["global_start_time"]
        resp = admin_client.post("/api/assessments/admin/assignments/", payload, format="json")
        assert resp.status_code == 400

    def test_null_start_time_rejected(self, admin_client, published_paper):
        payload = _payload(published_paper, global_start_time=None)
        resp = admin_client.post("/api/assessments/admin/assignments/", payload, format="json")
        assert resp.status_code == 400

    def test_cross_institution_paper_404s(self, admin_b_client, published_paper):
        resp = admin_b_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        assert resp.status_code == 404

    def test_non_admin_forbidden(self, student_client, published_paper):
        resp = student_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        assert resp.status_code == 403


# ── Duplicate/overlap guard (rewritten 2026-12-14, production-readiness
# audit) — the old check blocked ANY second assignment of the same paper to
# the same batch, even when department_sections scopes didn't overlap at
# all. It's now overlap-aware: two assignments of the same paper to the
# same batch are only blocked if they'd actually double-allocate a student.
# ─────────────────────────────────────────────────────────────────────────

class TestDuplicateAssignmentOverlapGuard:
    def _post(self, admin_client, paper, batch_id, department_sections=None, **overrides):
        payload = _payload(paper, batch_id=str(batch_id), **overrides)
        if department_sections is not None:
            payload["department_sections"] = department_sections
        with patch("assessments.views.fetch_batch_roster", return_value=[]), \
             patch("assessments.views.snapshot_roster_and_allocate", return_value=0):
            return admin_client.post("/api/assessments/admin/assignments/", payload, format="json")

    def test_same_paper_same_batch_both_unscoped_blocked(self, admin_client, published_paper):
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id)
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, batch_id)
        assert second.status_code == 400
        assert "overlapping assignment" in second.json()["message"]

    def test_same_paper_same_batch_disjoint_departments_both_allowed(self, admin_client, published_paper):
        # This is the exact gap the audit found: CSE and ECE never share a
        # student, so both assignments must be independently creatable and
        # run in parallel.
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id,
                            department_sections=[{"department": "CSE", "sections": []}])
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, batch_id,
                             department_sections=[{"department": "ECE", "sections": []}])
        assert second.status_code == 201

    def test_same_paper_same_batch_disjoint_sections_same_department_allowed(self, admin_client, published_paper):
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id,
                            department_sections=[{"department": "CSE", "sections": ["A", "B"]}])
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, batch_id,
                             department_sections=[{"department": "CSE", "sections": ["C", "D"]}])
        assert second.status_code == 201

    def test_same_paper_same_batch_overlapping_sections_blocked(self, admin_client, published_paper):
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id,
                            department_sections=[{"department": "CSE", "sections": ["A", "B"]}])
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, batch_id,
                             department_sections=[{"department": "CSE", "sections": ["B", "C"]}])
        assert second.status_code == 400

    def test_whole_department_overlaps_a_narrower_section_within_it(self, admin_client, published_paper):
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id,
                            department_sections=[{"department": "CSE", "sections": []}])
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, batch_id,
                             department_sections=[{"department": "CSE", "sections": ["A"]}])
        assert second.status_code == 400

    def test_unscoped_assignment_overlaps_any_scoped_one(self, admin_client, published_paper):
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id,
                            department_sections=[{"department": "CSE", "sections": []}])
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, batch_id)  # whole batch
        assert second.status_code == 400

    def test_overlap_check_is_case_insensitive(self, admin_client, published_paper):
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id,
                            department_sections=[{"department": "CSE", "sections": ["A"]}])
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, batch_id,
                             department_sections=[{"department": "cse", "sections": ["a"]}])
        assert second.status_code == 400

    def test_different_batch_never_blocked_regardless_of_overlap(self, admin_client, published_paper):
        first = self._post(admin_client, published_paper, uuid.uuid4())
        assert first.status_code == 201
        second = self._post(admin_client, published_paper, uuid.uuid4())
        assert second.status_code == 201

    def test_different_papers_same_batch_same_scope_both_allowed(self, admin_client, published_paper, paper_with_empty_set):
        # Explicit user decision (2026-12-14 audit): admins may freely
        # schedule two DIFFERENT papers against the exact same batch/scope
        # at overlapping times — only the student side (start-session) is
        # where a double-booking is actually prevented, not creation. A
        # second set/question is added so this paper also passes readiness.
        q = Question.objects.create(set=paper_with_empty_set.sets.first(), question_text="1+1?", marks=1)
        QuestionOption.objects.create(question=q, label="A", text="2", is_correct=True, order=1)
        QuestionOption.objects.create(question=q, label="B", text="3", order=2)
        batch_id = uuid.uuid4()
        first = self._post(admin_client, published_paper, batch_id)
        assert first.status_code == 201
        second = self._post(admin_client, paper_with_empty_set, batch_id)
        assert second.status_code == 201

    def test_closed_assignment_does_not_block_a_fully_overlapping_retake(self, admin_client, published_paper):
        batch_id = uuid.uuid4()
        first_resp = self._post(admin_client, published_paper, batch_id)
        assert first_resp.status_code == 201
        first = BatchAssignment.objects.get(pk=first_resp.json()["data"]["id"])
        first.status = ASSIGNMENT_STATUS_CLOSED
        first.save(update_fields=["status"])
        second = self._post(admin_client, published_paper, batch_id)
        assert second.status_code == 201


# ── Assignment-readiness checks (moved here from publish/, 2026-08-14) ─────
# publish/unpublish no longer gates anything — every one of these used to be
# a publish-time-only check (some just a warning, not even a hard block);
# now they're all enforced at assignment-creation time instead, since
# "assign" is the sole readiness gate left in the admin workflow.

class TestAssignmentReadinessChecks:
    def _paper_with_sets(self, set_specs):
        """set_specs: list of lists of (marks, mcq_type, correct_count) per question."""
        from assessments.models import MCQ_TYPE_MULTIPLE
        paper = QuestionPaper.objects.create(
            institution_id=INSTITUTION_A, title="Readiness Test Paper", created_by=ADMIN_USER_ID,
        )
        for i, questions in enumerate(set_specs):
            qset = QuestionSet.objects.create(paper=paper, label=f"Set {chr(65+i)}", order=i + 1)
            for j, (marks, mcq_type, correct_count) in enumerate(questions):
                q = Question.objects.create(set=qset, question_text=f"Q{j}?", marks=marks, mcq_type=mcq_type)
                QuestionOption.objects.create(question=q, label="A", text="opt A", is_correct=correct_count >= 1, order=1)
                QuestionOption.objects.create(question=q, label="B", text="opt B", is_correct=correct_count >= 2, order=2)
        return paper

    def test_unequal_question_counts_across_sets_rejected(self, admin_client):
        from assessments.models import MCQ_TYPE_SINGLE
        paper = self._paper_with_sets([
            [(1, MCQ_TYPE_SINGLE, 1)],
            [(1, MCQ_TYPE_SINGLE, 1), (1, MCQ_TYPE_SINGLE, 1)],
        ])
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(paper), format="json")
        assert resp.status_code == 400
        assert "unequal question counts" in resp.json()["message"]

    def test_unequal_marks_across_sets_rejected(self, admin_client):
        from assessments.models import MCQ_TYPE_SINGLE
        paper = self._paper_with_sets([
            [(1, MCQ_TYPE_SINGLE, 1)],
            [(2, MCQ_TYPE_SINGLE, 1)],
        ])
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(paper), format="json")
        assert resp.status_code == 400
        assert "unequal total marks" in resp.json()["message"]

    def test_multiple_correct_question_with_only_one_correct_rejected(self, admin_client):
        from assessments.models import MCQ_TYPE_MULTIPLE
        paper = self._paper_with_sets([[(1, MCQ_TYPE_MULTIPLE, 1)]])
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(paper), format="json")
        assert resp.status_code == 400
        assert "more than one correct option" in resp.json()["message"]

    def test_multiple_correct_question_with_two_correct_accepted(self, admin_client):
        from assessments.models import MCQ_TYPE_MULTIPLE
        paper = self._paper_with_sets([[(1, MCQ_TYPE_MULTIPLE, 2)]])
        with patch("assessments.views.fetch_batch_roster", return_value=[]), \
             patch("assessments.views.snapshot_roster_and_allocate", return_value=0):
            resp = admin_client.post("/api/assessments/admin/assignments/", _payload(paper), format="json")
        assert resp.status_code == 201

    def test_set_with_no_questions_rejected(self, admin_client):
        paper = QuestionPaper.objects.create(
            institution_id=INSTITUTION_A, title="Empty Set Paper", created_by=ADMIN_USER_ID,
        )
        QuestionSet.objects.create(paper=paper, label="Set A", order=1)
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(paper), format="json")
        assert resp.status_code == 400
        assert "has no questions" in resp.json()["message"]

    def test_equal_sets_with_valid_questions_accepted(self, admin_client, paper_with_empty_set):
        # paper_with_empty_set's single set has zero questions, so give it
        # one valid question first, then confirm readiness only cares about
        # real content (question count/options/correct-answer rules).
        from assessments.models import MCQ_TYPE_SINGLE
        qset = paper_with_empty_set.sets.first()
        q = Question.objects.create(set=qset, question_text="2+2?", marks=1, mcq_type=MCQ_TYPE_SINGLE)
        QuestionOption.objects.create(question=q, label="A", text="4", is_correct=True, order=1)
        QuestionOption.objects.create(question=q, label="B", text="5", is_correct=False, order=2)
        with patch("assessments.views.fetch_batch_roster", return_value=[]), \
             patch("assessments.views.snapshot_roster_and_allocate", return_value=0):
            resp = admin_client.post("/api/assessments/admin/assignments/", _payload(paper_with_empty_set), format="json")
        assert resp.status_code == 201


# ── Immutability lock (completes Task 2.2's stub) ───────────────────────────

class TestImmutabilityLock:
    @patch("assessments.views.fetch_batch_roster", return_value=[])
    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_paper_locks_once_assigned(self, mock_snap, mock_roster, admin_client, published_paper):
        mock_snap.return_value = 0
        assert published_paper.is_locked() is False
        admin_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        published_paper.refresh_from_db()
        assert published_paper.is_locked() is True

    @patch("assessments.views.fetch_batch_roster", return_value=[])
    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_locked_paper_rejects_question_edits(self, mock_snap, mock_roster, admin_client, published_paper):
        mock_snap.return_value = 0
        admin_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        question = published_paper.sets.first().questions.first()
        resp = admin_client.patch(
            f"/api/assessments/admin/questions/{question.id}/",
            {"question_text": "changed"}, format="json",
        )
        assert resp.status_code == 403
        question.refresh_from_db()
        assert question.question_text == "2+2?"


# ── Start ────────────────────────────────────────────────────────────────────

class TestStartAssignment:
    def _create_direct(self, paper, **overrides):
        # defaults.update(overrides), not a trailing **overrides on the
        # call — a couple of tests below override global_start_time
        # itself (test_preexisting_start_time_preserved), which would
        # collide with a hardcoded kwarg of the same name.
        defaults = dict(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )
        defaults.update(overrides)
        return BatchAssignment.objects.create(**defaults)

    def test_start_transitions_scheduled_to_live(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_LIVE
        assert assignment.global_start_time is not None

    def test_start_succeeds_without_rechecking_paper_readiness(self, admin_client, paper_with_empty_set):
        # Readiness (content completeness, correct-answer counts) is checked
        # once, at assignment-creation time (get_assignment_readiness_blockers)
        # — Start must not re-run it. This directly created assignment
        # bypasses that create-time check (as _create_direct always has),
        # using a paper whose set has no questions, to prove Start doesn't
        # care about paper content at all.
        assignment = self._create_direct(paper_with_empty_set)
        resp = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_LIVE

    def test_start_twice_is_noop_not_error(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        first = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        second = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert first.status_code == 200
        assert second.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_LIVE

    def test_start_closed_assignment_rejected(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_CLOSED)
        resp = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert resp.status_code == 409

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = student_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert resp.status_code == 403

    def test_cross_institution_404(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_b_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert resp.status_code == 404
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_SCHEDULED

    def test_preexisting_start_time_preserved(self, admin_client, published_paper):
        preset = timezone.now() + timedelta(minutes=30)
        assignment = self._create_direct(published_paper, global_start_time=preset)
        admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assignment.refresh_from_db()
        assert abs((assignment.global_start_time - preset).total_seconds()) < 1


# ── Start — early override (added 2026-11-12, user decision) ───────────────
# global_start_time is now mandatory and drives the auto-start sweep. Start
# Exam clicked before that moment is a deliberate override, requiring an
# explicit confirm_early_start=true in the request body — see
# AdminAssignmentStartView.patch's own comment for the full reasoning.

class TestStartAssignmentEarlyOverride:
    def _create_direct(self, paper, **overrides):
        defaults = dict(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() + timedelta(hours=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )
        defaults.update(overrides)
        return BatchAssignment.objects.create(**defaults)

    def test_early_start_without_confirm_rejected_with_code(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert resp.status_code == 409
        body = resp.json()
        assert body["errors"]["code"] == "START_TIME_NOT_REACHED"
        assert "scheduled_start_time" in body["errors"]
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_SCHEDULED

    def test_early_start_with_confirm_succeeds(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/start/",
            {"confirm_early_start": True}, format="json",
        )
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_LIVE

    def test_early_start_confirm_does_not_change_scheduled_start_time(self, admin_client, published_paper):
        # Overriding the WHEN-it-goes-live decision must never silently
        # rewrite the admin's own declared schedule — see
        # AdminAssignmentStartView.patch's comment on this exact point.
        original = timezone.now() + timedelta(hours=1)
        assignment = self._create_direct(published_paper, global_start_time=original)
        admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/start/",
            {"confirm_early_start": True}, format="json",
        )
        assignment.refresh_from_db()
        assert abs((assignment.global_start_time - original).total_seconds()) < 1

    def test_start_after_scheduled_time_needs_no_confirm(self, admin_client, published_paper):
        # Once the scheduled moment has genuinely passed, a plain Start
        # click (no override flag) must succeed outright — the confirmation
        # is only for jumping the queue, not a permanent extra step.
        assignment = self._create_direct(published_paper, global_start_time=timezone.now() - timedelta(minutes=1))
        resp = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/start/")
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_LIVE

    def test_confirm_early_start_false_still_blocked(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/start/",
            {"confirm_early_start": False}, format="json",
        )
        assert resp.status_code == 409


# ── Edit (added 2026-11-12, user decision) ──────────────────────────────────
# Editable only while SCHEDULED — AdminAssignmentDetailView.patch's own gate
# matches the assignment's own lifecycle rather than "has any student
# started writing": LIVE blocks editing even with zero students allocated
# yet, since LIVE is the moment this assignment's terms became binding.

class TestEditAssignment:
    def _create_direct(self, paper, **overrides):
        defaults = dict(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() + timedelta(hours=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )
        defaults.update(overrides)
        return BatchAssignment.objects.create(**defaults)

    def test_edit_scheduled_assignment_succeeds(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        new_start = timezone.now() + timedelta(hours=2)
        new_expire = timezone.now() + timedelta(hours=5)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {
                "global_start_time": new_start.isoformat(),
                "global_expire_time": new_expire.isoformat(),
                "exam_duration_minutes": 90,
                "pass_cutoff_percentage": 50,
                "show_result_to_student": False,
            },
            format="json",
        )
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.exam_duration_minutes == 90
        assert assignment.pass_cutoff_percentage == 50
        assert assignment.show_result_to_student is False
        assert abs((assignment.global_start_time - new_start).total_seconds()) < 1
        assert abs((assignment.global_expire_time - new_expire).total_seconds()) < 1

    def test_paper_field_rejected(self, admin_client, published_paper, paper_no_sets):
        assignment = self._create_direct(published_paper)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"paper": str(paper_no_sets.id)}, format="json",
        )
        assert resp.status_code == 400
        assignment.refresh_from_db()
        assert assignment.paper_id == published_paper.id

    def test_batch_id_field_rejected(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        original_batch = assignment.batch_id
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"batch_id": str(uuid.uuid4())}, format="json",
        )
        assert resp.status_code == 400
        assignment.refresh_from_db()
        assert assignment.batch_id == original_batch

    def test_live_assignment_cannot_be_edited(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_LIVE)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"exam_duration_minutes": 90}, format="json",
        )
        assert resp.status_code == 403
        assignment.refresh_from_db()
        assert assignment.exam_duration_minutes == 60

    def test_closed_assignment_cannot_be_edited(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_CLOSED)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"exam_duration_minutes": 90}, format="json",
        )
        assert resp.status_code == 403
        assignment.refresh_from_db()
        assert assignment.exam_duration_minutes == 60

    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_department_sections_change_triggers_resync(self, mock_snap, admin_client, published_paper):
        mock_snap.return_value = 4
        assignment = self._create_direct(published_paper, department_sections=[{"department": "CSE", "sections": []}])
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"department_sections": [{"department": "CSE", "sections": []}, {"department": "ECE", "sections": []}]}, format="json",
        )
        assert resp.status_code == 200
        assert resp.json()["data"]["new_allocations"] == 4
        mock_snap.assert_called_once()
        assignment.refresh_from_db()
        assert assignment.department_sections == [{"department": "CSE", "sections": []}, {"department": "ECE", "sections": []}]

    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_department_sections_unchanged_does_not_resync(self, mock_snap, admin_client, published_paper):
        assignment = self._create_direct(published_paper, department_sections=[{"department": "CSE", "sections": []}])
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"exam_duration_minutes": 75}, format="json",
        )
        assert resp.status_code == 200
        assert "new_allocations" not in resp.json()["data"]
        mock_snap.assert_not_called()

    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_department_sections_change_resync_failure_returns_502_but_keeps_other_edits(self, mock_snap, admin_client, published_paper):
        mock_snap.side_effect = RuntimeError("user-service unreachable")
        assignment = self._create_direct(published_paper, department_sections=[{"department": "CSE", "sections": []}])
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"department_sections": [{"department": "CSE", "sections": []}, {"department": "ECE", "sections": []}], "exam_duration_minutes": 75}, format="json",
        )
        assert resp.status_code == 502
        assignment.refresh_from_db()
        # The field edit itself already committed before the resync attempt
        # — a roster-sync failure shouldn't roll back an otherwise-valid edit.
        assert assignment.exam_duration_minutes == 75
        assert assignment.department_sections == [{"department": "CSE", "sections": []}, {"department": "ECE", "sections": []}]

    def test_cross_institution_404(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_b_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"exam_duration_minutes": 90}, format="json",
        )
        assert resp.status_code == 404

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = student_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/",
            {"exam_duration_minutes": 90}, format="json",
        )
        assert resp.status_code == 403


# ── Close ────────────────────────────────────────────────────────────────────

class TestCloseAssignment:
    def _create_direct(self, paper, **overrides):
        return BatchAssignment.objects.create(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID, **overrides,
        )

    def test_close_before_any_session_exists(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_LIVE)
        resp = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/close/")
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_close_is_idempotent(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_CLOSED)
        resp = admin_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/close/")
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_cross_institution_404(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_LIVE)
        resp = admin_b_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/close/")
        assert resp.status_code == 404
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_LIVE

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_LIVE)
        resp = student_client.patch(f"/api/assessments/admin/assignments/{assignment.id}/close/")
        assert resp.status_code == 403


# ── Reopen (added 2026-11-14, user decision) ────────────────────────────────
# Brings a CLOSED assignment back online with a new start/expire window —
# for the "N students were absent" case — WITHOUT creating a second
# assignment row. The key guarantee this whole feature rests on:
# AssessmentSession's unique_together = ("assignment", "student_id") plus
# StudentAssignmentStartSessionView's resume-first branch already means a
# student who attempted under this assignment gets their own terminal
# session back, never a fresh attempt, the moment they hit Start again —
# proven directly in test_student_with_existing_terminal_session_is_
# resumed_not_given_a_fresh_attempt_after_reopen below. A no-show's
# original StudentSetAllocation is untouched by Close, so they fall
# straight through to ordinary session creation once reopened — that path
# is the same one test_student_assignments.py's
# test_starts_session_when_live already covers for any LIVE assignment,
# reopened or freshly created; not re-tested here.

class TestReopenAssignment:
    def _create_direct(self, paper, **overrides):
        defaults = dict(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(hours=4),
            global_expire_time=timezone.now() - timedelta(hours=1),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
            status=ASSIGNMENT_STATUS_CLOSED,
        )
        defaults.update(overrides)
        return BatchAssignment.objects.create(**defaults)

    def _reopen(self, client, assignment, **time_overrides):
        payload = {
            "global_start_time": (timezone.now() + timedelta(minutes=5)).isoformat(),
            "global_expire_time": (timezone.now() + timedelta(hours=2)).isoformat(),
        }
        payload.update(time_overrides)
        return client.patch(f"/api/assessments/admin/assignments/{assignment.id}/reopen/", payload, format="json")

    def test_reopen_closed_assignment_succeeds_and_sets_scheduled(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        new_start = timezone.now() + timedelta(minutes=10)
        new_expire = timezone.now() + timedelta(hours=3)
        resp = self._reopen(
            admin_client, assignment,
            global_start_time=new_start.isoformat(), global_expire_time=new_expire.isoformat(),
        )
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_SCHEDULED
        assert abs((assignment.global_start_time - new_start).total_seconds()) < 1
        assert abs((assignment.global_expire_time - new_expire).total_seconds()) < 1

    def test_reopen_rejects_scheduled_assignment(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_SCHEDULED)
        resp = self._reopen(admin_client, assignment)
        assert resp.status_code == 409
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_SCHEDULED

    def test_reopen_rejects_live_assignment(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_LIVE)
        resp = self._reopen(admin_client, assignment)
        assert resp.status_code == 409
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_LIVE

    def test_reopen_rejects_deleted_assignment(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, is_deleted=True)
        resp = self._reopen(admin_client, assignment)
        assert resp.status_code == 403
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_reopen_requires_both_start_and_expire_time(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/reopen/",
            {"global_start_time": (timezone.now() + timedelta(minutes=5)).isoformat()},
            format="json",
        )
        assert resp.status_code == 400
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_reopen_rejects_expire_before_start(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        start = timezone.now() + timedelta(hours=2)
        expire = timezone.now() + timedelta(minutes=5)
        resp = self._reopen(admin_client, assignment, global_start_time=start.isoformat(), global_expire_time=expire.isoformat())
        assert resp.status_code == 400
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_reopen_rejects_expire_in_the_past(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        start = timezone.now() - timedelta(hours=2)
        expire = timezone.now() - timedelta(minutes=5)
        resp = self._reopen(admin_client, assignment, global_start_time=start.isoformat(), global_expire_time=expire.isoformat())
        assert resp.status_code == 400
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_reopen_rejects_unexpected_fields(self, admin_client, published_paper):
        # Reopen only ever touches timing — department_sections, duration,
        # cutoff etc. are the generic edit endpoint's job (SCHEDULED-only),
        # not this one's.
        assignment = self._create_direct(published_paper)
        resp = self._reopen(admin_client, assignment, pass_cutoff_percentage=90)
        assert resp.status_code == 400
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_reopen_rejects_when_another_live_assignment_exists_for_same_paper_and_batch(
        self, admin_client, published_paper,
    ):
        batch_id = uuid.uuid4()
        assignment = self._create_direct(published_paper, batch_id=batch_id)
        BatchAssignment.objects.create(
            paper=published_paper, batch_id=batch_id, institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID, status=ASSIGNMENT_STATUS_LIVE,
        )
        resp = self._reopen(admin_client, assignment)
        assert resp.status_code == 409
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_reopen_does_not_rerun_readiness_blockers(self, admin_client, paper_with_empty_set):
        # Readiness is checked once at creation time — this directly
        # created CLOSED assignment bypasses that check (as _create_direct
        # always does), using a paper whose set has no questions, to prove
        # reopen doesn't care about paper content at all (it can't have
        # regressed: QuestionPaper.is_locked() already locks on SCHEDULED,
        # LIVE, *or* CLOSED).
        assignment = self._create_direct(paper_with_empty_set)
        resp = self._reopen(admin_client, assignment)
        assert resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_SCHEDULED

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = self._reopen(student_client, assignment)
        assert resp.status_code == 403

    def test_cross_institution_404(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = self._reopen(admin_b_client, assignment)
        assert resp.status_code == 404
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_CLOSED

    def test_student_with_existing_terminal_session_is_resumed_not_given_a_fresh_attempt_after_reopen(
        self, admin_client, student_client, published_paper,
    ):
        # The actual point of this feature: a student who already finished
        # (auto-submitted or submitted) under THIS assignment must never
        # get a second attempt just because the admin reopened it for the
        # no-shows. No new "already attempted" check was written for
        # this — StudentAssignmentStartSessionView's existing resume-first
        # lookup (by assignment+student_id) already guarantees it.
        qset = published_paper.sets.first()
        assignment = self._create_direct(published_paper)
        StudentSetAllocation.objects.create(assignment=assignment, student_id=STUDENT_USER_ID, set=qset)
        old_session = AssessmentSession.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=qset,
            paper=published_paper, ends_at=timezone.now() - timedelta(hours=1),
            status=SESSION_STATUS_AUTO_SUBMITTED,
        )

        reopen_resp = self._reopen(admin_client, assignment)
        assert reopen_resp.status_code == 200
        assignment.refresh_from_db()
        assert assignment.status == ASSIGNMENT_STATUS_SCHEDULED

        # Flip LIVE the same way the auto-start sweep would, then try to
        # start again as the same student.
        BatchAssignment.objects.filter(pk=assignment.pk).update(status=ASSIGNMENT_STATUS_LIVE)
        resp = student_client.post(f"/api/assessments/student/assignments/{assignment.id}/start-session/")

        assert resp.status_code == 200
        body = resp.json()
        assert body["message"] == "Session resumed"
        assert body["data"]["session_id"] == str(old_session.id)
        assert body["data"]["status"] == SESSION_STATUS_AUTO_SUBMITTED
        # Still exactly one session for this student under this
        # assignment — the unique_together constraint was never even
        # tested, because resume returned before any create was attempted.
        assert AssessmentSession.objects.filter(assignment=assignment, student_id=STUDENT_USER_ID).count() == 1


# ── Resync roster ────────────────────────────────────────────────────────────

class TestResyncRoster:
    def _create_direct(self, paper):
        return BatchAssignment.objects.create(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )

    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_resync_returns_new_allocation_count(self, mock_snap, admin_client, published_paper):
        mock_snap.return_value = 3
        assignment = self._create_direct(published_paper)
        resp = admin_client.post(f"/api/assessments/admin/assignments/{assignment.id}/resync-roster/")
        assert resp.status_code == 200
        assert resp.json()["data"]["new_allocations"] == 3

    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_resync_failure_returns_502(self, mock_snap, admin_client, published_paper):
        mock_snap.side_effect = RuntimeError("unreachable")
        assignment = self._create_direct(published_paper)
        resp = admin_client.post(f"/api/assessments/admin/assignments/{assignment.id}/resync-roster/")
        assert resp.status_code == 502

    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_cross_institution_404(self, mock_snap, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_b_client.post(f"/api/assessments/admin/assignments/{assignment.id}/resync-roster/")
        assert resp.status_code == 404
        mock_snap.assert_not_called()

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = student_client.post(f"/api/assessments/admin/assignments/{assignment.id}/resync-roster/")
        assert resp.status_code == 403


# ── Extend stub ──────────────────────────────────────────────────────────────

class TestExtendSessionStub:
    def _create_direct(self, paper):
        return BatchAssignment.objects.create(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )

    def test_valid_assignment_but_no_session_yet_returns_clean_404(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{uuid.uuid4()}/extend/"
        )
        assert resp.status_code == 404

    def test_assignment_not_owned_by_admin_404s(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_b_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{uuid.uuid4()}/extend/"
        )
        assert resp.status_code == 404

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = student_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{uuid.uuid4()}/extend/"
        )
        assert resp.status_code == 403

    def test_extend_minutes_over_cap_rejected_cleanly(self, admin_client, published_paper):
        # Task 12.2's abuse-hardening audit: an unbounded extend_minutes
        # used to crash this endpoint with an unhandled OverflowError
        # ("date value out of range") once ends_at + timedelta(minutes=...)
        # exceeded datetime's representable range — this must be a clean
        # 400, not a 500.
        assignment = self._create_direct(published_paper)
        original_ends_at = timezone.now() + timedelta(hours=1)
        session = AssessmentSession.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=published_paper.sets.first(),
            ends_at=original_ends_at,
        )
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/extend/",
            {"extend_minutes": 999999999999}, format="json",
        )
        assert resp.status_code == 400
        session.refresh_from_db()
        assert abs((session.ends_at - original_ends_at).total_seconds()) < 5

    def test_extend_minutes_within_cap_succeeds(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        original_ends_at = timezone.now() + timedelta(hours=1)
        session = AssessmentSession.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=published_paper.sets.first(),
            ends_at=original_ends_at,
        )
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/extend/",
            {"extend_minutes": 30}, format="json",
        )
        assert resp.status_code == 200
        session.refresh_from_db()
        assert abs((session.ends_at - (original_ends_at + timedelta(minutes=30))).total_seconds()) < 5

    def test_successful_extend_logs_an_activity_event(self, admin_client, published_paper):
        # 2026-08-18: part of the session timeline's "every single action"
        # requirement — an admin extension affects the exam and belongs in
        # the audit trail, even though it's server-authored, not
        # client-reported like every other ActivityLog row.
        from assessments.models import ActivityLog
        assignment = self._create_direct(published_paper)
        session = AssessmentSession.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=published_paper.sets.first(),
            ends_at=timezone.now() + timedelta(hours=1),
        )
        admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/extend/",
            {"extend_minutes": 15}, format="json",
        )
        log = ActivityLog.objects.get(session=session)
        assert log.event_type == "admin_extended_time"
        assert log.metadata == {"added_minutes": 15}

    def test_rejected_extend_does_not_log_an_activity_event(self, admin_client, published_paper):
        # Negative case: a 400/409 rejection must not write a misleading
        # "the time was extended" event for an extension that never happened.
        from assessments.models import ActivityLog
        assignment = self._create_direct(published_paper)
        session = AssessmentSession.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=published_paper.sets.first(),
            ends_at=timezone.now() + timedelta(hours=1),
        )
        resp = admin_client.patch(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/extend/",
            {"extend_minutes": 0}, format="json",
        )
        assert resp.status_code == 400
        assert not ActivityLog.objects.filter(session=session).exists()


# ── Reset (retest) ───────────────────────────────────────────────────────────

class TestResetSessionStub:
    def _create_direct(self, paper, status=ASSIGNMENT_STATUS_LIVE):
        return BatchAssignment.objects.create(
            paper=paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID, status=status,
        )

    def _submitted_session(self, assignment, paper):
        session = AssessmentSession.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=paper.sets.first(),
            ends_at=timezone.now() + timedelta(hours=1), status=SESSION_STATUS_AUTO_SUBMITTED,
        )
        question = paper.sets.first().questions.first()
        AssessmentResponse.objects.create(session=session, question=question, selected_option_ids=["x"])
        ActivityLog.objects.create(session=session, event_type=ACTIVITY_EVENT_TAB_SWITCH, occurred_at=timezone.now())
        result = ResultSummary.objects.create(
            session=session, assignment=assignment, student_id=STUDENT_USER_ID, institution_id=INSTITUTION_A,
            started_at=timezone.now() - timedelta(minutes=30), ended_at=timezone.now(),
            duration_seconds=1800, score=1, total_marks=1, status=SESSION_STATUS_AUTO_SUBMITTED,
        )
        return session, result

    def test_rejected_when_assignment_not_live(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper, status=ASSIGNMENT_STATUS_CLOSED)
        session, result = self._submitted_session(assignment, published_paper)
        resp = admin_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/reset/",
            {"reason": "retest requested"}, format="json",
        )
        assert resp.status_code == 409
        assert "live" in resp.json()["message"].lower()
        assert AssessmentSession.objects.filter(pk=session.pk).exists()

    def test_missing_reason_rejected(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        session, result = self._submitted_session(assignment, published_paper)
        resp = admin_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/reset/",
            {"reason": "   "}, format="json",
        )
        assert resp.status_code == 400
        assert AssessmentSession.objects.filter(pk=session.pk).exists()

    def test_in_progress_session_rejected(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        session = AssessmentSession.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=published_paper.sets.first(),
            ends_at=timezone.now() + timedelta(hours=1),
        )
        resp = admin_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/reset/",
            {"reason": "retest requested"}, format="json",
        )
        assert resp.status_code == 409
        assert AssessmentSession.objects.filter(pk=session.pk).exists()

    def test_no_session_404(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{uuid.uuid4()}/reset/",
            {"reason": "retest requested"}, format="json",
        )
        assert resp.status_code == 404

    def test_successful_reset_erases_everything_and_logs_audit_row(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        session, result = self._submitted_session(assignment, published_paper)
        resp = admin_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/reset/",
            {"reason": "malpractice dispute resolved, retest approved"}, format="json",
        )
        assert resp.status_code == 200
        assert not AssessmentSession.objects.filter(pk=session.pk).exists()
        assert not ResultSummary.objects.filter(pk=result.pk).exists()
        assert not AssessmentResponse.objects.filter(session_id=session.pk).exists()
        assert not ActivityLog.objects.filter(session_id=session.pk).exists()

        audit = RetestReset.objects.get(assignment=assignment, student_id=STUDENT_USER_ID)
        assert audit.reason == "malpractice dispute resolved, retest approved"
        assert audit.reset_by == ADMIN_USER_ID
        assert audit.previous_score == 1
        assert audit.previous_total_marks == 1
        assert audit.previous_status == SESSION_STATUS_AUTO_SUBMITTED

    def test_after_reset_student_can_start_a_fresh_session(self, admin_client, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        session, result = self._submitted_session(assignment, published_paper)
        StudentSetAllocation.objects.create(
            assignment=assignment, student_id=STUDENT_USER_ID, set=published_paper.sets.first(),
        )
        admin_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/reset/",
            {"reason": "retest requested"}, format="json",
        )
        resp = student_client.post(f"/api/assessments/student/assignments/{assignment.id}/start-session/")
        assert resp.status_code == 201
        new_session = AssessmentSession.objects.get(assignment=assignment, student_id=STUDENT_USER_ID)
        assert new_session.pk != session.pk
        assert new_session.status == "IN_PROGRESS"

    def test_cross_institution_404(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        session, result = self._submitted_session(assignment, published_paper)
        resp = admin_b_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/reset/",
            {"reason": "retest requested"}, format="json",
        )
        assert resp.status_code == 404
        assert AssessmentSession.objects.filter(pk=session.pk).exists()

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        session, result = self._submitted_session(assignment, published_paper)
        resp = student_client.post(
            f"/api/assessments/admin/assignments/{assignment.id}/sessions/{session.id}/reset/",
            {"reason": "retest requested"}, format="json",
        )
        assert resp.status_code == 403


# ── Status ───────────────────────────────────────────────────────────────────

class TestAssignmentStatus:
    @patch("assessments.views.fetch_batch_roster", return_value=[])
    @patch("assessments.views.snapshot_roster_and_allocate")
    def test_status_before_any_session_exists(self, mock_snap, mock_roster, admin_client, published_paper):
        mock_snap.return_value = 7
        resp = admin_client.post("/api/assessments/admin/assignments/", _payload(published_paper), format="json")
        assignment_id = resp.json()["data"]["id"]

        status_resp = admin_client.get(f"/api/assessments/admin/assignments/{assignment_id}/status/")
        assert status_resp.status_code == 200
        body = status_resp.json()["data"]
        assert body["status"] == ASSIGNMENT_STATUS_SCHEDULED
        # student_count_completed is now populated (Task 5.1) — 0 since no
        # AssessmentSession exists yet for this brand-new assignment.
        assert body["student_count_completed"] == 0

    def test_cross_institution_404(self, admin_b_client, published_paper):
        assignment = BatchAssignment.objects.create(
            paper=published_paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )
        resp = admin_b_client.get(f"/api/assessments/admin/assignments/{assignment.id}/status/")
        assert resp.status_code == 404

    def test_non_admin_forbidden(self, student_client, published_paper):
        assignment = BatchAssignment.objects.create(
            paper=published_paper, batch_id=uuid.uuid4(), institution_id=INSTITUTION_A,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )
        resp = student_client.get(f"/api/assessments/admin/assignments/{assignment.id}/status/")
        assert resp.status_code == 403


# ── List & detail (previously untested — Task 12.1's audit) ──────────────────

class TestAssignmentListAndDetail:
    def _create_direct(self, paper, institution_id=INSTITUTION_A):
        return BatchAssignment.objects.create(
            paper=paper, batch_id=uuid.uuid4(), institution_id=institution_id,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )

    def test_list_excludes_other_institutions_assignments(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_b_client.get("/api/assessments/admin/assignments/")
        assert resp.status_code == 200
        ids = [a["id"] for a in resp.json()["results"]]
        assert str(assignment.id) not in ids

    def test_list_non_admin_forbidden(self, student_client):
        resp = student_client.get("/api/assessments/admin/assignments/")
        assert resp.status_code == 403

    def test_detail_cross_institution_404(self, admin_b_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_b_client.get(f"/api/assessments/admin/assignments/{assignment.id}/")
        assert resp.status_code == 404

    def test_detail_non_admin_forbidden(self, student_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = student_client.get(f"/api/assessments/admin/assignments/{assignment.id}/")
        assert resp.status_code == 403

    def test_detail_own_institution_succeeds(self, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        resp = admin_client.get(f"/api/assessments/admin/assignments/{assignment.id}/")
        assert resp.status_code == 200
        assert resp.json()["data"]["id"] == str(assignment.id)


class TestAssignmentListCreatorEnrichment:
    """"Created by <name>" on each assignment card (frontend/admin/
    assessments/assign/page.tsx) — created_by_name/created_by_email
    resolved via core.auth_service_client.resolve_user_names, same
    enrichment pattern as the papers list (TestPaperListCreatorEnrichment,
    test_admin_papers.py). This is the ASSIGNMENT's own creator, not
    necessarily the paper's. conftest.py's autouse _mock_resolve_user_names
    fixture stubs this to {} for every other test in the suite; these tests
    override it locally to verify the enrichment wiring itself."""

    def _create_direct(self, paper, institution_id=INSTITUTION_A):
        return BatchAssignment.objects.create(
            paper=paper, batch_id=uuid.uuid4(), institution_id=institution_id,
            global_start_time=timezone.now() - timedelta(minutes=1),
            global_expire_time=timezone.now() + timedelta(hours=3),
            exam_duration_minutes=60, created_by=ADMIN_USER_ID,
        )

    @patch("assessments.views.resolve_user_names")
    def test_resolved_name_and_email_attached_to_each_row(self, mock_resolve, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        mock_resolve.return_value = {
            str(ADMIN_USER_ID): {"name": "Dr. Author", "email": "author@test.com"},
        }
        resp = admin_client.get("/api/assessments/admin/assignments/")
        assert resp.status_code == 200
        row = next(a for a in resp.json()["results"] if a["id"] == str(assignment.id))
        assert row["created_by_name"] == "Dr. Author"
        assert row["created_by_email"] == "author@test.com"
        mock_resolve.assert_called_once()
        assert mock_resolve.call_args[0][0] == [str(ADMIN_USER_ID)]

    @patch("assessments.views.resolve_user_names")
    def test_unresolved_creator_gets_empty_strings_not_an_error(self, mock_resolve, admin_client, published_paper):
        assignment = self._create_direct(published_paper)
        mock_resolve.return_value = {}
        resp = admin_client.get("/api/assessments/admin/assignments/")
        assert resp.status_code == 200
        row = next(a for a in resp.json()["results"] if a["id"] == str(assignment.id))
        assert row["created_by_name"] == ""
        assert row["created_by_email"] == ""

    @patch("assessments.views.resolve_user_names")
    def test_empty_assignments_list_never_calls_resolve(self, mock_resolve, admin_b_client):
        resp = admin_b_client.get("/api/assessments/admin/assignments/")
        assert resp.status_code == 200
        assert resp.json()["results"] == []
        mock_resolve.assert_not_called()
