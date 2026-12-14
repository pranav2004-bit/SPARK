import json
import logging
from django.db import models, transaction, IntegrityError
from core.auth_client import create_student_auth, set_student_active, delete_student_auth
from users.models import OutboxEvent
from django.db.models import Count, Q
from django.contrib.auth.hashers import make_password
from rest_framework.views import APIView
from rest_framework.permissions import AllowAny, SAFE_METHODS
from rest_framework.generics import get_object_or_404

from core.permissions import IsAdminUser, IsStudentUser, IsAdminOrSuperAdmin, IsSuperAdminUser, IsITUser, IsAdminOrSuperAdminOrIT
from core.pagination import StandardResultsPagination
from core.responses import success_response, error_response
from .models import Batch, Student, Inquiry, ScrollConfig, ScrollUpdate, OutboxEvent
from .serializers import (
    BatchSerializer,
    StudentListSerializer, StudentDetailSerializer,
    StudentCreateSerializer, StudentEditSerializer,
    StudentProfileSerializer,
    InquirySerializer,
    ScrollConfigSerializer, ScrollUpdateSerializer, ScrollReorderSerializer,
    OutboxEventSerializer,
)

logger = logging.getLogger(__name__)


# ── Health ─────────────────────────────────────────────────────────────────────

class HealthView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = []  # never throttle — polled at high frequency by health checks

    def get(self, request):
        from django.db import connection
        from django.core.cache import cache

        db_ok = False
        try:
            connection.ensure_connection()
            db_ok = True
        except Exception:
            pass

        redis_ok = False
        try:
            cache.set("health_check", "ok", 5)
            redis_ok = cache.get("health_check") == "ok"
        except Exception:
            pass

        status = "ok" if (db_ok and redis_ok) else "degraded"
        return success_response(data={
            "status": status,
            "service": "user-service",
            "db": "ok" if db_ok else "error",
            "redis": "ok" if redis_ok else "error",
        })


# ── Batches ────────────────────────────────────────────────────────────────────

def _batch_queryset(institution_id=None):
    qs = Batch.objects.annotate(student_count=Count("students")).order_by("-created_at")
    if institution_id:
        qs = qs.filter(institution_id=institution_id)
    return qs


class BatchListCreateView(APIView):
    def get_permissions(self):
        # Admin/Super Admin/IT can all read; only IT can create.
        if self.request.method in SAFE_METHODS:
            return [IsAdminOrSuperAdminOrIT()]
        return [IsITUser()]

    def get(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        if request.user.role == "super_admin":
            institution_id = None
        qs = _batch_queryset(institution_id)
        return success_response(data=BatchSerializer(qs, many=True).data)

    def post(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        serializer = BatchSerializer(data=request.data, context={"institution_id": institution_id})
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        batch = serializer.save(institution_id=institution_id)
        result = BatchSerializer(Batch.objects.annotate(student_count=Count("students")).get(pk=batch.pk))
        return success_response(data=result.data, message="Batch created successfully", status_code=201)


class BatchDetailView(APIView):
    def get_permissions(self):
        # Admin/Super Admin/IT can all read; only IT can update/delete.
        if self.request.method in SAFE_METHODS:
            return [IsAdminOrSuperAdminOrIT()]
        return [IsITUser()]

    def _get_batch(self, pk, institution_id=None):
        qs = Batch.objects.annotate(student_count=Count("students"))
        if institution_id:
            qs = qs.filter(institution_id=institution_id)
        return get_object_or_404(qs, pk=pk)

    def _institution_id(self, request):
        if request.user.role == "super_admin":
            return None
        return getattr(request.user, "institution_id", None)

    def get(self, request, pk):
        batch = self._get_batch(pk, self._institution_id(request))
        return success_response(data=BatchSerializer(batch).data)

    def put(self, request, pk):
        institution_id = self._institution_id(request)
        batch = self._get_batch(pk, institution_id)
        serializer = BatchSerializer(batch, data=request.data, context={"institution_id": institution_id})
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        serializer.save()
        updated = Batch.objects.annotate(student_count=Count("students")).get(pk=pk)
        return success_response(data=BatchSerializer(updated).data, message="Batch updated successfully")

    def patch(self, request, pk):
        institution_id = self._institution_id(request)
        batch = self._get_batch(pk, institution_id)
        serializer = BatchSerializer(batch, data=request.data, partial=True, context={"institution_id": institution_id})
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        serializer.save()
        updated = Batch.objects.annotate(student_count=Count("students")).get(pk=pk)
        return success_response(data=BatchSerializer(updated).data, message="Batch updated successfully")

    def delete(self, request, pk):
        institution_id = self._institution_id(request)
        batch = self._get_batch(pk, institution_id)
        if batch.students.exists():
            return error_response(message="Cannot delete batch with existing students", status_code=400)
        batch.delete()
        return success_response(message="Batch deleted successfully")


# ── Students (Admin) ───────────────────────────────────────────────────────────

def _student_queryset(institution_id=None):
    qs = Student.objects.select_related("batch").order_by("-created_at")
    if institution_id:
        qs = qs.filter(institution_id=institution_id)
    return qs


def _apply_student_filters(qs, request):
    search = request.query_params.get("search", "").strip()
    department = request.query_params.get("department", "").strip()
    # Plural, comma-separated — added for the admin Assign page's live
    # "students attending this assessment" count, which can scope to more
    # than one department at once. Matched case-insensitively against a
    # stripped-and-lowered set, mirroring assessment-service's
    # snapshot_roster_and_allocate exactly (assessments/allocation.py) so
    # the preview count and the actual allocation never disagree. Composes
    # with `department` (singular) only in that both narrow further if both
    # are somehow passed together; no existing caller does that.
    departments = request.query_params.get("departments", "").strip()
    section = request.query_params.get("section", "").strip()
    # JSON-encoded list of {"department": str, "sections": [str, ...]}
    # (added 2026-11-14, user decision) — pairs each department with its
    # OWN section narrowing, unlike `departments`/`section` above which
    # are two independent flat filters (department="CSE" AND section="A"
    # would also match an ECE-A student if ECE were somehow in a second
    # filter at the same time — this param exists specifically so "CSE
    # section A" and "ECE section C" can be expressed together without
    # that cross-contamination). Matching logic is a deliberate mirror of
    # assessment-service's snapshot_roster_and_allocate (assessments/
    # allocation.py) so this endpoint's live preview count — the admin
    # Assign page's "students attending this assessment" — is never wrong
    # relative to what an actual assignment creation would allocate.
    department_sections_raw = request.query_params.get("department_sections", "").strip()
    batch_id = request.query_params.get("batch_id", "").strip()
    if search:
        qs = qs.filter(
            Q(student_id__icontains=search) | Q(fullname__icontains=search)
        )
    if department:
        qs = qs.filter(department__iexact=department)
    if departments:
        wanted = [d.strip() for d in departments.split(",") if d.strip()]
        if wanted:
            match = Q()
            for d in wanted:
                match |= Q(department__iexact=d)
            qs = qs.filter(match)
    if section:
        qs = qs.filter(section__iexact=section)
    if department_sections_raw:
        try:
            entries = json.loads(department_sections_raw)
        except (TypeError, ValueError):
            entries = []
        if isinstance(entries, list):
            match = Q()
            any_valid = False
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                dept = str(entry.get("department") or "").strip()
                if not dept:
                    continue
                any_valid = True
                raw_sections = entry.get("sections") or []
                sections = (
                    [str(s).strip() for s in raw_sections if str(s).strip()]
                    if isinstance(raw_sections, list) else []
                )
                if sections:
                    sect_match = Q()
                    for s in sections:
                        sect_match |= Q(section__iexact=s)
                    match |= (Q(department__iexact=dept) & sect_match)
                else:
                    match |= Q(department__iexact=dept)
            if any_valid:
                qs = qs.filter(match)
    if batch_id:
        qs = qs.filter(batch_id=batch_id)
    return qs


class AdminStudentListCreateView(APIView):
    # Students module removed entirely from both Admin and Super Admin
    # (2026-08-19) — IT is the sole owner of this endpoint, read and write
    # alike. Batches (including a batch's own roster) remains the shared
    # read-only module for Admin/Super Admin; this standalone student
    # search/list is not part of that.
    permission_classes = [IsITUser]

    def get(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        qs = _apply_student_filters(_student_queryset(institution_id), request)
        paginator = StandardResultsPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(StudentListSerializer(page, many=True).data)

    def post(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        serializer = StudentCreateSerializer(data=request.data, context={"institution_id": institution_id})
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        student = serializer.save()
        return success_response(
            data={
                **StudentDetailSerializer(student).data,
                "password": getattr(student, "_default_password", None),
            },
            message="Student created successfully",
            status_code=201,
        )


class AdminStudentDetailView(APIView):
    # Students module removed entirely from both Admin and Super Admin
    # (2026-08-19) — see AdminStudentListCreateView above.
    permission_classes = [IsITUser]

    def _institution_id(self, request):
        return getattr(request.user, "institution_id", None)

    def _get(self, pk, institution_id=None):
        return get_object_or_404(_student_queryset(institution_id), pk=pk)

    def get(self, request, pk):
        return success_response(data=StudentDetailSerializer(self._get(pk, self._institution_id(request))).data)

    def put(self, request, pk):
        institution_id = self._institution_id(request)
        student = self._get(pk, institution_id)
        serializer = StudentEditSerializer(student, data=request.data, partial=False)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        serializer.save()
        return success_response(data=StudentDetailSerializer(self._get(pk, institution_id)).data, message="Student updated")

    def patch(self, request, pk):
        institution_id = self._institution_id(request)
        student = self._get(pk, institution_id)
        serializer = StudentEditSerializer(student, data=request.data, partial=True)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        serializer.save()
        return success_response(data=StudentDetailSerializer(self._get(pk, institution_id)).data, message="Student updated")

    def delete(self, request, pk):
        institution_id = self._institution_id(request)
        student = self._get(pk, institution_id)
        student_id = student.student_id
        user_id = str(student.user_id)

        # Atomic: delete the profile AND enqueue the auth cleanup in one
        # transaction.  If the HTTP response never reaches the client (crash,
        # timeout), the outbox event survives and the worker retries the
        # auth-service call.  The student can no longer log in after the auth
        # account is removed; the outbox worker delivers that within seconds
        # under normal conditions.
        with transaction.atomic():
            student.delete()
            OutboxEvent.objects.create(
                event_type=OutboxEvent.EventType.DELETE_STUDENT_AUTH,
                payload={
                    'version': 1,
                    'student_id': student_id,
                    'user_id': user_id,
                },
            )

        return success_response(message="Student deleted successfully")


class AdminStudentToggleStatusView(APIView):
    permission_classes = [IsITUser]

    def patch(self, request, pk):
        institution_id = getattr(request.user, "institution_id", None)
        student = get_object_or_404(Student, pk=pk, institution_id=institution_id)
        student.is_active = not student.is_active
        student.save(update_fields=["is_active"])
        set_student_active(student.student_id, student.is_active)
        return success_response(
            data={"is_active": student.is_active},
            message=f"Student {'enabled' if student.is_active else 'disabled'} successfully",
        )


class AdminBatchStudentsView(APIView):
    permission_classes = [IsAdminOrSuperAdminOrIT]

    def get(self, request, batch_id):
        institution_id = None if request.user.role == "super_admin" else getattr(request.user, "institution_id", None)
        qs = Batch.objects.filter(pk=batch_id)
        if institution_id:
            qs = qs.filter(institution_id=institution_id)
        get_object_or_404(qs)
        students = _apply_student_filters(_student_queryset(institution_id).filter(batch_id=batch_id), request)
        paginator = StandardResultsPagination()
        page = paginator.paginate_queryset(students, request)
        return paginator.get_paginated_response(StudentListSerializer(page, many=True).data)


# ── Bulk Student Import ────────────────────────────────────────────────────────

class AdminStudentBulkCreateView(APIView):
    permission_classes = [IsITUser]
    MAX_IMPORT = 1000

    def post(self, request):
        student_ids_raw = request.data.get("student_ids")
        department = str(request.data.get("department", "")).strip()
        # Mandatory, same as department/batch_id (changed 2026-11-13, user
        # decision) — one shared value applied to every imported row in
        # this batch, same as department/batch_id already work here (not a
        # per-row CSV column).
        section = str(request.data.get("section", "") or "").strip().upper()
        batch_id = request.data.get("batch_id", "")
        institution_id = getattr(request.user, "institution_id", None)

        if not isinstance(student_ids_raw, list):
            return error_response(message="student_ids must be a list of strings.", status_code=400)
        if not department:
            return error_response(message="department is required.", status_code=400)
        if not section or not (len(section) == 1 and section.isalpha()):
            return error_response(message="section is required and must be a single letter A-Z.", status_code=400)

        try:
            batch_qs = Batch.objects.filter(pk=batch_id)
            if institution_id:
                batch_qs = batch_qs.filter(institution_id=institution_id)
            batch = batch_qs.get()
        except (Batch.DoesNotExist, Exception):
            return error_response(message="Batch not found.", status_code=400)

        sanitized = [str(x).strip().upper() if x is not None else "" for x in student_ids_raw]
        if not sanitized:
            return error_response(message="No student IDs provided.", status_code=400)
        if len(sanitized) > self.MAX_IMPORT:
            return error_response(
                message=f"Maximum {self.MAX_IMPORT} students per import. Received {len(sanitized)}.",
                status_code=400,
            )

        non_empty = [s for s in sanitized if s]
        existing_ids: set = set(
            Student.objects.filter(student_id__in=non_empty).values_list("student_id", flat=True)
        )

        results = []
        seen: set = set()
        created_count = 0
        rejected_count = 0
        # Every created row in this batch gets the same shared default
        # password (same `default_password` argument throughout) — captured
        # once from the first successful auth-service call and reported back
        # at the top level, rather than re-fetched or assumed per row.
        default_password = None

        for raw_id in sanitized:
            if not raw_id:
                results.append({"student_id": "(empty)", "status": "rejected", "reason": "Empty student ID"})
                rejected_count += 1
                continue

            if len(raw_id) > 100:
                results.append({"student_id": raw_id[:30] + "…", "status": "rejected", "reason": "Student ID exceeds 100 characters"})
                rejected_count += 1
                continue

            if raw_id in seen:
                results.append({"student_id": raw_id, "status": "rejected", "reason": "Duplicate in import file"})
                rejected_count += 1
                continue
            seen.add(raw_id)

            if raw_id in existing_ids:
                results.append({"student_id": raw_id, "status": "rejected", "reason": "Student ID already exists"})
                rejected_count += 1
                continue

            try:
                import uuid as _uuid
                user_id = _uuid.uuid4()

                # Create auth account first; skip this student on failure.
                try:
                    created_password = create_student_auth(
                        user_id=str(user_id),
                        student_id=raw_id,
                        institution_id=str(institution_id) if institution_id else None,
                    )
                    if default_password is None:
                        default_password = created_password
                except RuntimeError as exc:
                    results.append({"student_id": raw_id, "status": "rejected", "reason": f"Auth error: {exc}"})
                    rejected_count += 1
                    continue

                with transaction.atomic():
                    Student.objects.create(
                        user_id=user_id,
                        student_id=raw_id,
                        department=department,
                        section=section,
                        batch=batch,
                        institution_id=institution_id,
                    )
                existing_ids.add(raw_id)
                results.append({"student_id": raw_id, "status": "created"})
                created_count += 1

            except IntegrityError as exc:
                # Profile creation failed after auth account was created — roll back auth.
                delete_student_auth(raw_id)
                results.append({"student_id": raw_id, "status": "rejected", "reason": "Student ID already exists (conflict)"})
                rejected_count += 1
                logger.warning("Bulk create IntegrityError for %s: %s", raw_id, exc)

            except Exception as exc:
                delete_student_auth(raw_id)
                results.append({"student_id": raw_id, "status": "rejected", "reason": "Server error"})
                rejected_count += 1
                logger.error("Bulk create error for %s: %s", raw_id, exc, exc_info=True)

        return success_response(
            data={
                "total": len(sanitized),
                "created": created_count,
                "rejected": rejected_count,
                "results": results,
                "default_password": default_password,
            },
            message=f"Import complete: {created_count} created, {rejected_count} rejected.",
        )


# ── Student: Own Profile ───────────────────────────────────────────────────────

class StudentMeView(APIView):
    permission_classes = [IsStudentUser]

    def _get_student(self, request):
        return get_object_or_404(
            Student.objects.select_related("batch"),
            user_id=request.user.id,
            is_active=True,
        )

    def get(self, request):
        return success_response(data=StudentProfileSerializer(self._get_student(request)).data)

    def put(self, request):
        student = self._get_student(request)
        serializer = StudentProfileSerializer(student, data=request.data, partial=False)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        first_save = not student.is_profile_completed
        serializer.save()
        if first_save:
            student.refresh_from_db()
            student.is_profile_completed = True
            student.save(update_fields=["is_profile_completed"])
        return success_response(
            data=StudentProfileSerializer(student).data,
            message="Profile updated successfully",
        )

    def patch(self, request):
        student = self._get_student(request)
        serializer = StudentProfileSerializer(student, data=request.data, partial=True)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        first_save = not student.is_profile_completed
        serializer.save()
        if first_save:
            student.refresh_from_db()
            student.is_profile_completed = True
            student.save(update_fields=["is_profile_completed"])
        return success_response(
            data=StudentProfileSerializer(student).data,
            message="Profile updated successfully",
        )


# ── Inquiries ─────────────────────────────────────────────────────────────────

class StudentInquiryView(APIView):
    permission_classes = [IsStudentUser]

    def post(self, request):
        message = str(request.data.get("message", "")).strip()
        if not message:
            return error_response(message="Message cannot be empty.", status_code=400)
        if len(message) < 10:
            return error_response(message="Message must be at least 10 characters.", status_code=400)
        if len(message) > 2000:
            return error_response(message="Message cannot exceed 2000 characters.", status_code=400)

        student = get_object_or_404(Student, user_id=request.user.id, is_active=True)
        inquiry = Inquiry.objects.create(student=student, message=message)
        return success_response(data=InquirySerializer(inquiry).data, status_code=201, message="Inquiry submitted.")


class AdminInquiryListView(APIView):
    """Moved from Admin to IT (2026-08-18) — same endpoint, ownership
    transferred wholesale, not duplicated."""
    permission_classes = [IsITUser]

    def get(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        qs = (
            Inquiry.objects
            .select_related("student", "student__batch")
            .filter(student__institution_id=institution_id)
            .order_by("-created_at")
        )
        if request.query_params.get("unread") == "true":
            qs = qs.filter(is_read=False)
        paginator = StandardResultsPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(InquirySerializer(page, many=True).data)


class AdminInquiryMarkReadView(APIView):
    """Moved from Admin to IT (2026-08-18) — same endpoint, ownership
    transferred wholesale, not duplicated."""
    permission_classes = [IsITUser]

    def patch(self, request, pk):
        institution_id = getattr(request.user, "institution_id", None)
        inquiry = get_object_or_404(
            Inquiry.objects.select_related("student"),
            pk=pk,
            student__institution_id=institution_id,
        )
        inquiry.is_read = True
        inquiry.save(update_fields=["is_read"])
        return success_response(data=InquirySerializer(inquiry).data, message="Marked as read.")


# ── Scroll Config & Updates ───────────────────────────────────────────────────

class AdminScrollConfigView(APIView):
    # Opened to Super Admin 2026-08-20, mirroring the Scrollbar module Admin
    # already had — both roles manage their own institution's announcement bar.
    permission_classes = [IsAdminOrSuperAdmin]

    def _get_config(self, institution_id):
        config, _ = ScrollConfig.objects.get_or_create(institution_id=institution_id)
        return config

    def get(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        return success_response(data=ScrollConfigSerializer(self._get_config(institution_id)).data)

    def patch(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        config = self._get_config(institution_id)
        serializer = ScrollConfigSerializer(config, data=request.data, partial=True)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        serializer.save()
        return success_response(data=serializer.data, message="Scroll configuration updated.")


class AdminScrollUpdateListCreateView(APIView):
    permission_classes = [IsAdminOrSuperAdmin]

    def get(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        updates = ScrollUpdate.objects.filter(institution_id=institution_id)
        return success_response(data=ScrollUpdateSerializer(updates, many=True).data)

    def post(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        max_order = ScrollUpdate.objects.filter(institution_id=institution_id).aggregate(m=models.Max("order"))["m"] or 0
        data = {**request.data, "order": max_order + 1}
        serializer = ScrollUpdateSerializer(data=data)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        update = serializer.save(institution_id=institution_id)
        return success_response(data=ScrollUpdateSerializer(update).data, status_code=201, message="Scroll update created.")


class AdminScrollUpdateDetailView(APIView):
    permission_classes = [IsAdminOrSuperAdmin]

    def _get(self, pk, institution_id):
        return get_object_or_404(ScrollUpdate, pk=pk, institution_id=institution_id)

    def get(self, request, pk):
        institution_id = getattr(request.user, "institution_id", None)
        return success_response(data=ScrollUpdateSerializer(self._get(pk, institution_id)).data)

    def patch(self, request, pk):
        institution_id = getattr(request.user, "institution_id", None)
        item = self._get(pk, institution_id)
        serializer = ScrollUpdateSerializer(item, data=request.data, partial=True)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        serializer.save()
        return success_response(data=serializer.data, message="Scroll update saved.")

    def delete(self, request, pk):
        institution_id = getattr(request.user, "institution_id", None)
        self._get(pk, institution_id).delete()
        return success_response(message="Scroll update deleted.")


class AdminScrollReorderView(APIView):
    permission_classes = [IsAdminOrSuperAdmin]

    def post(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        serializer = ScrollReorderSerializer(data=request.data)
        if not serializer.is_valid():
            return error_response(message="Validation failed", errors=serializer.errors, status_code=400)
        ids = serializer.validated_data["ids"]
        updates = {str(u.pk): u for u in ScrollUpdate.objects.filter(pk__in=ids, institution_id=institution_id)}
        if len(updates) != len(ids):
            return error_response(message="One or more IDs not found.", status_code=400)
        to_save = []
        for position, uid in enumerate(ids):
            item = updates[str(uid)]
            item.order = position
            to_save.append(item)
        ScrollUpdate.objects.bulk_update(to_save, ["order"])
        scoped = ScrollUpdate.objects.filter(institution_id=institution_id)
        return success_response(data=ScrollUpdateSerializer(scoped, many=True).data, message="Order saved.")


class StudentScrollView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        institution_id = getattr(request.user, "institution_id", None)
        try:
            config = ScrollConfig.objects.get(institution_id=institution_id)
        except ScrollConfig.DoesNotExist:
            config = None
        is_enabled = config.is_enabled if config else False
        direction = config.direction if config else "left"
        updates = (
            ScrollUpdate.objects.filter(institution_id=institution_id)
            if is_enabled else ScrollUpdate.objects.none()
        )
        return success_response(data={
            "is_enabled": is_enabled,
            "direction": direction,
            "updates": ScrollUpdateSerializer(updates, many=True).data,
        })


# ── Super Admin: Outbox Dead-Letter Queue ─────────────────────────────────────

class OutboxDeadLetterListView(APIView):
    """
    GET /api/users/admin/outbox/dead-letters/
    Returns a paginated list of dead_letter OutboxEvent records, newest first.
    Permission: IsITUser only (moved from Super Admin, 2026-08-18 — same
    endpoint, ownership transferred wholesale, not duplicated).
    """
    permission_classes = [IsITUser]

    def get(self, request):
        qs = OutboxEvent.objects.filter(
            status=OutboxEvent.Status.DEAD_LETTER
        ).order_by('-created_at')
        paginator = StandardResultsPagination()
        page = paginator.paginate_queryset(qs, request)
        return paginator.get_paginated_response(OutboxEventSerializer(page, many=True).data)


class OutboxDeadLetterRetryView(APIView):
    """
    POST /api/users/admin/outbox/dead-letters/<pk>/retry/
    Resets a single dead_letter event back to pending so the worker picks it
    up on the next poll cycle.  Returns 404 if the event does not exist or is
    not currently in dead_letter status.
    Permission: IsITUser only (moved from Super Admin, 2026-08-18).
    """
    permission_classes = [IsITUser]

    def post(self, request, pk):
        event = get_object_or_404(
            OutboxEvent,
            pk=pk,
            status=OutboxEvent.Status.DEAD_LETTER,
        )
        event.status = OutboxEvent.Status.PENDING
        event.retry_after = None
        event.last_error = ''
        event.save(update_fields=['status', 'retry_after', 'last_error'])
        logger.info(
            "Super admin manually retried dead-letter outbox event %s (student_id=%s).",
            event.id, event.payload.get('student_id', '?'),
        )
        return success_response(
            data=OutboxEventSerializer(event).data,
            message="Event reset to pending — worker will retry on next poll.",
        )


class OutboxHealthView(APIView):
    """
    GET /api/users/admin/outbox/health/
    Returns event counts per status for a health summary widget.
    Permission: IsITUser only (moved from Super Admin, 2026-08-18).
    """
    permission_classes = [IsITUser]

    def get(self, request):
        counts = (
            OutboxEvent.objects
            .values('status')
            .annotate(count=models.Count('id'))
        )
        data = {row['status']: row['count'] for row in counts}
        return success_response(data={
            'pending':    data.get('pending',    0),
            'processing': data.get('processing', 0),
            'done':       data.get('done',       0),
            'dead_letter': data.get('dead_letter', 0),
        })


# ── IT Dashboard (added 2026-11-14, user decision) ──────────────────────────
# The student/batch/section half of the dashboard — auth-service's own
# ITDashboardStatsView covers departments/admins/super_admins (this
# service's institution-isolation convention: no cross-service FK, so
# department here is just whatever free-text string each Student has, not
# validated against auth-service's own Department list; the frontend
# composes both endpoints and does that merge). Deliberately uncached, same
# reasoning as that endpoint: the user's own explicit requirement is
# "100% accuracy... update automatically every time," and these are cheap
# aggregate queries at this platform's real scale (a few thousand students
# at most), so live computation is the simplest way to actually guarantee
# that rather than a cache with its own invalidation surface to get wrong.

def _empty_bucket():
    return {"total": 0, "active": 0}


def _finalize_buckets(buckets: dict, key_name: str) -> list:
    """{key: {total, active}} -> sorted [{key_name: key, total, active,
    inactive}, ...] — shared by every department/section breakdown below,
    institution-wide and per-batch alike."""
    return sorted(
        (
            {key_name: key, "total": v["total"], "active": v["active"], "inactive": v["total"] - v["active"]}
            for key, v in buckets.items()
        ),
        key=lambda row: row[key_name],
    )


def _finalize_department_buckets(dept_buckets: dict, dept_sections: dict) -> list:
    """Same as _finalize_buckets(dept_buckets, "department") but each row
    also carries its own `sections` breakdown (scoped to that department,
    not a flat cross-department tally) — used by the per-batch "by
    department" list so a batch's section counts are nested inside the
    department they belong to, same reasoning as the institution-wide
    sections_per_department below."""
    return sorted(
        (
            {
                "department": dept,
                "total": v["total"],
                "active": v["active"],
                "inactive": v["total"] - v["active"],
                "sections": _finalize_buckets(dept_sections.get(dept, {}), "section"),
            }
            for dept, v in dept_buckets.items()
        ),
        key=lambda row: row["department"],
    )


class ITDashboardStatsView(APIView):
    permission_classes = [IsITUser]

    def get(self, request):
        institution_id = getattr(request.user, "institution_id", None)

        students_qs = Student.objects.filter(institution_id=institution_id)
        students_total = students_qs.count()
        students_active = students_qs.filter(is_active=True).count()

        # One grouped query, reshaped in Python into every breakdown the
        # dashboard needs (by department, by department-then-section, per
        # batch, and within each batch) — avoids a separate query per
        # batch/department/section combination. Aggregated in Python rather
        # than a
        # Postgres-only JSON aggregate, matching assessment-service's own
        # convention (_department_comparison, _malpractice_breakdown) for
        # staying portable across the Postgres/SQLite split this project
        # already supports.
        rows = (
            students_qs.values("batch_id", "batch__batch_name", "department", "section")
            .annotate(total=Count("id"), active=Count("id", filter=Q(is_active=True)))
        )

        by_department: dict = {}
        # batch_id (str) -> {"batch_name", "total", "active", "by_department": {}, "by_section": {}}
        batch_breakdowns: dict = {}
        # (department, section) -> {total, active} — deliberately NOT a
        # flat cross-department section tally (removed 2026-11-14, user
        # decision: a global "Section A" count that silently lumps
        # CSE-A with ECE-A together was never a meaningful number) —
        # every section breakdown is scoped to its own department.
        dept_section_counts: dict = {}

        for row in rows:
            dept = row["department"] or ""
            section = row["section"] or ""
            batch_id = str(row["batch_id"])
            total, active = row["total"], row["active"]

            d = by_department.setdefault(dept, _empty_bucket())
            d["total"] += total; d["active"] += active

            b = batch_breakdowns.setdefault(batch_id, {
                "batch_name": row["batch__batch_name"], "total": 0, "active": 0,
                "by_department": {}, "dept_sections": {},
            })
            b["total"] += total; b["active"] += active
            bd = b["by_department"].setdefault(dept, _empty_bucket())
            bd["total"] += total; bd["active"] += active
            bs = b["dept_sections"].setdefault(dept, {}).setdefault(section, _empty_bucket())
            bs["total"] += total; bs["active"] += active

            ds = dept_section_counts.setdefault((dept, section), _empty_bucket())
            ds["total"] += total; ds["active"] += active

        # Every batch in the institution, including ones with zero students
        # — "number of batches, number of students in those batches" means
        # every batch, not just ones that happen to already have students.
        batches_result = []
        for batch in Batch.objects.filter(institution_id=institution_id).values("id", "batch_name"):
            batch_id = str(batch["id"])
            b = batch_breakdowns.get(batch_id, {"total": 0, "active": 0, "by_department": {}, "dept_sections": {}})
            batches_result.append({
                "id": batch_id,
                "batch_name": batch["batch_name"],
                "total": b["total"],
                "active": b["active"],
                "inactive": b["total"] - b["active"],
                "by_department": _finalize_department_buckets(b["by_department"], b["dept_sections"]),
            })
        batches_result.sort(key=lambda row: row["batch_name"])

        # Group the (department, section) counts back up by department —
        # each department's own `sections` list carries real student
        # counts per section, not just which letters exist.
        by_dept_sections: dict = {}
        for (dept, section), counts in dept_section_counts.items():
            by_dept_sections.setdefault(dept, {})[section] = counts

        sections_per_department = sorted(
            (
                {
                    "department": dept,
                    "section_count": len(sections),
                    "sections": _finalize_buckets(sections, "section"),
                }
                for dept, sections in by_dept_sections.items()
            ),
            key=lambda row: row["department"],
        )

        return success_response(data={
            "students": {
                "total": students_total,
                "active": students_active,
                "inactive": students_total - students_active,
                "by_department": _finalize_buckets(by_department, "department"),
            },
            "sections_per_department": sections_per_department,
            "batches": batches_result,
        })
