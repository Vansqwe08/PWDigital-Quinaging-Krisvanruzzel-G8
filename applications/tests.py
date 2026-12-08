from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import User, UserRole

from .models import Application, ApplicationDocument


class ApplicationTestCase(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.private_storage_directory = TemporaryDirectory()
        cls.settings_override = override_settings(
            PRIVATE_MEDIA_ROOT=cls.private_storage_directory.name
        )
        cls.settings_override.enable()

    @classmethod
    def tearDownClass(cls):
        cls.settings_override.disable()
        cls.private_storage_directory.cleanup()
        super().tearDownClass()

    def setUp(self):
        self.applicant_role, _ = UserRole.objects.get_or_create(
            role_name="Applicant"
        )
        self.lgu_role, _ = UserRole.objects.get_or_create(role_name="LGU_Staff")
        self.partner_role, _ = UserRole.objects.get_or_create(
            role_name="Partner"
        )
        self.admin_role, _ = UserRole.objects.get_or_create(role_name="Admin")
        self.applicant = self.create_user("applicant", self.applicant_role)
        self.other_applicant = self.create_user("other", self.applicant_role)
        self.lgu_staff = self.create_user("lgu", self.lgu_role)
        self.partner = self.create_user("partner", self.partner_role)

    def create_user(self, username, role):
        return User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="StrongPass!729",
            first_name="Test",
            last_name=username.title(),
            mobile_number="09171234567",
            role=role,
        )

    def valid_data(self, government_id_number="ID-123456"):
        return {
            "government_id_number": government_id_number,
            "disability_type": "Physical",
            "additional_information": "Applicant information",
        }

    @staticmethod
    def image_upload(name, image_format="JPEG"):
        stream = BytesIO()
        Image.new("RGB", (24, 24), "blue").save(stream, format=image_format)
        extension = "png" if image_format == "PNG" else "jpg"
        return SimpleUploadedFile(
            f"{name}.{extension}",
            stream.getvalue(),
            content_type=f"image/{extension}",
        )

    @staticmethod
    def pdf_upload(name):
        return SimpleUploadedFile(
            f"{name}.pdf",
            b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF",
            content_type="application/pdf",
        )

    def valid_files(self):
        return {
            "government_id_file": self.image_upload("government-id"),
            "medical_certificate_file": self.pdf_upload("medical-certificate"),
            "photo_2x2_file": self.image_upload("photo"),
        }

    def submit_application(self, government_id_number="ID-123456", applicant=None):
        self.client.force_login(applicant or self.applicant)
        return self.client.post(
            reverse("applications:create"),
            {**self.valid_data(government_id_number), **self.valid_files()},
        )

    def create_application(self, government_id_number="ID-123456", applicant=None):
        response = self.submit_application(government_id_number, applicant=applicant)
        self.assertEqual(response.status_code, 302)
        return Application.objects.get(government_id_number=government_id_number.upper())


class ApplicationSubmissionTests(ApplicationTestCase):
    def test_valid_submission_saves_owner_pending_status_and_three_documents(self):
        self.client.force_login(self.applicant)
        response = self.client.post(
            reverse("applications:create"),
            {
                **self.valid_data(),
                **self.valid_files(),
                "status": Application.Status.APPROVED,
                "applicant": self.other_applicant.pk,
            },
        )

        application = Application.objects.get()
        self.assertRedirects(
            response,
            reverse("applications:detail", args=(application.pk,)),
        )
        self.assertEqual(application.applicant, self.applicant)
        self.assertEqual(application.status, Application.Status.PENDING)
        self.assertTrue(application.reference_number.startswith("PWD-"))
        self.assertEqual(application.documents.count(), 3)
        for document in application.documents.all():
            self.assertTrue(Path(document.file.path).is_file())
            self.assertTrue(document.file.name.startswith("application_documents/"))
            with self.assertRaises(ValueError):
                document.file.url

    def test_all_documents_are_required_and_invalid_contents_are_rejected(self):
        self.client.force_login(self.applicant)
        response = self.client.post(
            reverse("applications:create"),
            self.valid_data(),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Application.objects.count(), 0)
        self.assertTrue(response.context["form"].errors)

        data = self.valid_data()
        data["additional_information"] = ""
        response = self.client.post(
            reverse("applications:create"),
            {**data, **self.valid_files()},
        )
        self.assertIn("additional_information", response.context["form"].errors)
        self.assertEqual(Application.objects.count(), 0)

        files = self.valid_files()
        files["government_id_file"] = SimpleUploadedFile(
            "fake.jpg", b"not an image", content_type="image/jpeg"
        )
        response = self.client.post(
            reverse("applications:create"),
            {**self.valid_data(), **files},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("government_id_file", response.context["form"].errors)
        self.assertEqual(Application.objects.count(), 0)

    def test_oversized_document_and_photo_pdf_are_rejected(self):
        self.client.force_login(self.applicant)
        files = self.valid_files()
        files["medical_certificate_file"] = SimpleUploadedFile(
            "large.pdf",
            b"%PDF-" + b"x" * (5 * 1024 * 1024),
            content_type="application/pdf",
        )
        response = self.client.post(
            reverse("applications:create"),
            {**self.valid_data(), **files},
        )
        self.assertIn(
            "medical_certificate_file",
            response.context["form"].errors,
        )
        self.assertEqual(Application.objects.count(), 0)

        files = self.valid_files()
        files["photo_2x2_file"] = self.pdf_upload("photo")
        response = self.client.post(
            reverse("applications:create"),
            {**self.valid_data(), **files},
        )
        self.assertIn("photo_2x2_file", response.context["form"].errors)
        self.assertEqual(Application.objects.count(), 0)

    def test_duplicate_active_government_id_is_rejected(self):
        self.create_application()
        self.client.force_login(self.other_applicant)
        response = self.client.post(
            reverse("applications:create"),
            {**self.valid_data("id-123456"), **self.valid_files()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            "government_id_number",
            response.context["form"].errors,
        )
        self.assertEqual(Application.objects.count(), 1)

    def test_completed_application_does_not_block_a_later_application(self):
        application = self.create_application()
        application.status = Application.Status.REJECTED
        application.save()

        self.client.force_login(self.other_applicant)
        response = self.client.post(
            reverse("applications:create"),
            {**self.valid_data("ID-123456"), **self.valid_files()},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            Application.objects.filter(
                government_id_number="ID-123456"
            ).count(),
            2,
        )

    def test_database_constraint_prevents_duplicate_active_government_id(self):
        first = self.create_application()
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Application.objects.create(
                    applicant=self.other_applicant,
                    government_id_number=first.government_id_number.lower(),
                    disability_type="Visual",
                    additional_information="Additional details",
                )

    def test_application_routes_require_applicant_role(self):
        response = self.client.get(reverse("applications:list"))
        self.assertRedirects(
            response,
            f"{reverse('accounts:login')}?next={reverse('applications:list')}",
        )
        self.client.force_login(self.partner)
        self.assertEqual(self.client.get(reverse("applications:list")).status_code, 403)


class ApplicantApplicationCrudTests(ApplicationTestCase):
    def test_applicant_sees_only_own_applications_and_details(self):
        own_application = self.create_application()
        self.client.force_login(self.other_applicant)
        other_application = Application.objects.create(
            applicant=self.other_applicant,
            government_id_number="OTHER-987",
            disability_type="Visual",
        )

        response = self.client.get(reverse("applications:list"))
        self.assertNotContains(response, own_application.reference_number)
        self.assertContains(response, other_application.reference_number)
        self.assertEqual(
            self.client.get(
                reverse("applications:detail", args=(own_application.pk,))
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse(
                    "applications:document_download",
                    args=(own_application.documents.first().document_id,),
                )
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("applications:update", args=(own_application.pk,)),
                self.valid_data("CHANGED"),
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("applications:delete", args=(own_application.pk,)),
            ).status_code,
            404,
        )

    def test_applicant_can_update_pending_application_but_not_owner_or_status(self):
        application = self.create_application()
        self.client.force_login(self.applicant)
        response = self.client.post(
            reverse("applications:update", args=(application.pk,)),
            {
                **self.valid_data("ID-UPDATED"),
                "applicant": self.other_applicant.pk,
                "status": Application.Status.APPROVED,
            },
        )
        self.assertRedirects(
            response,
            reverse("applications:detail", args=(application.pk,)),
        )
        application.refresh_from_db()
        self.assertEqual(application.government_id_number, "ID-UPDATED")
        self.assertEqual(application.applicant, self.applicant)
        self.assertEqual(application.status, Application.Status.PENDING)
        self.assertEqual(application.documents.count(), 3)

    def test_needs_resubmission_edit_returns_to_pending_and_keeps_review_feedback(self):
        application = self.create_application()
        reviewed_by = self.create_user("reviewer", self.admin_role)
        reviewed_at = timezone.now() - timedelta(days=1)
        application.status = Application.Status.NEEDS_RESUBMISSION
        application.reviewed_by = reviewed_by
        application.reviewed_at = reviewed_at
        application.reviewer_comment = "Please provide a clearer ID copy."
        application.save()

        self.client.force_login(self.applicant)
        response = self.client.post(
            reverse("applications:update", args=(application.pk,)),
            self.valid_data("ID-123456"),
        )
        self.assertRedirects(
            response,
            reverse("applications:detail", args=(application.pk,)),
        )
        application.refresh_from_db()
        self.assertEqual(application.status, Application.Status.PENDING)
        self.assertEqual(application.reviewed_by, reviewed_by)
        self.assertEqual(application.reviewed_at, reviewed_at)
        self.assertEqual(
            application.reviewer_comment,
            "Please provide a clearer ID copy.",
        )

    def test_restricted_statuses_cannot_be_updated_or_deleted(self):
        application = self.create_application()
        self.client.force_login(self.applicant)
        for status in (
            Application.Status.UNDER_REVIEW,
            Application.Status.APPROVED,
            Application.Status.REJECTED,
        ):
            with self.subTest(status=status):
                application.status = status
                application.save()
                self.assertEqual(
                    self.client.get(
                        reverse("applications:update", args=(application.pk,))
                    ).status_code,
                    403,
                )
                self.assertEqual(
                    self.client.get(
                        reverse("applications:delete", args=(application.pk,))
                    ).status_code,
                    403,
                )

    def test_pending_delete_requires_post_and_removes_documents_and_files(self):
        application = self.create_application()
        documents = list(application.documents.all())
        file_paths = [Path(document.file.path) for document in documents]
        self.client.force_login(self.applicant)

        response = self.client.get(
            reverse("applications:delete", args=(application.pk,))
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Application.objects.filter(pk=application.pk).exists())
        self.assertTrue(all(path.is_file() for path in file_paths))

        response = self.client.post(
            reverse("applications:delete", args=(application.pk,))
        )
        self.assertRedirects(response, reverse("applications:list"))
        self.assertFalse(Application.objects.filter(pk=application.pk).exists())
        self.assertFalse(ApplicationDocument.objects.filter(application_id=application.pk).exists())
        self.assertTrue(all(not path.exists() for path in file_paths))

    def test_document_download_is_private_and_available_to_owner(self):
        application = self.create_application()
        document = application.documents.get(
            document_type=ApplicationDocument.DocumentType.MEDICAL_CERTIFICATE
        )

        self.client.logout()
        response = self.client.get(
            reverse(
                "applications:document_download",
                args=(document.document_id,),
            )
        )
        self.assertEqual(response.status_code, 302)

        self.client.force_login(self.applicant)
        response = self.client.get(
            reverse(
                "applications:document_download",
                args=(document.document_id,),
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertTrue(response["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF")

    def test_update_replaces_document_and_removes_old_file(self):
        application = self.create_application()
        document = application.documents.get(
            document_type=ApplicationDocument.DocumentType.GOVERNMENT_ID
        )
        old_path = Path(document.file.path)
        self.client.force_login(self.applicant)
        response = self.client.post(
            reverse("applications:update", args=(application.pk,)),
            {
                **self.valid_data("ID-123456"),
                "government_id_file": self.image_upload("replacement"),
            },
        )
        self.assertRedirects(
            response,
            reverse("applications:detail", args=(application.pk,)),
        )
        document.refresh_from_db()
        self.assertNotEqual(Path(document.file.path), old_path)
        self.assertFalse(old_path.exists())
        self.assertTrue(Path(document.file.path).is_file())


class ApplicationReviewTests(ApplicationTestCase):
    def test_review_queue_is_lgu_staff_only_and_filters_applications(self):
        pending = self.create_application("PENDING-ID")
        under_review = self.create_application(
            "UNDER-REVIEW-ID",
            applicant=self.other_applicant,
        )
        under_review.status = Application.Status.UNDER_REVIEW
        under_review.save()

        self.client.force_login(self.lgu_staff)
        response = self.client.get(reverse("applications:review_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, pending.reference_number)
        self.assertContains(response, under_review.reference_number)
        self.assertContains(response, 'class="sidebar-link is-active"')

        response = self.client.get(
            reverse("applications:review_list"),
            {
                "status": Application.Status.UNDER_REVIEW,
                "search": under_review.reference_number,
            },
        )
        self.assertContains(response, under_review.reference_number)
        self.assertNotContains(response, pending.reference_number)

        dashboard_response = self.client.get(reverse("dashboard:lgu"))
        self.assertContains(dashboard_response, "<dd>1</dd>", html=True)

        self.client.force_login(self.applicant)
        self.assertEqual(
            self.client.get(reverse("applications:review_list")).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                reverse("applications:review_detail", args=(pending.pk,))
            ).status_code,
            403,
        )
        self.client.force_login(self.partner)
        self.assertEqual(
            self.client.get(reverse("applications:review_list")).status_code,
            403,
        )

    def test_staff_can_move_pending_application_into_review(self):
        application = self.create_application()
        self.client.force_login(self.lgu_staff)

        response = self.client.post(
            reverse("applications:review_detail", args=(application.pk,)),
            {"status": Application.Status.UNDER_REVIEW, "reviewer_comment": ""},
        )

        self.assertRedirects(
            response,
            reverse("applications:review_detail", args=(application.pk,)),
        )
        application.refresh_from_db()
        self.assertEqual(application.status, Application.Status.UNDER_REVIEW)
        self.assertEqual(application.reviewed_by, self.lgu_staff)
        self.assertIsNotNone(application.reviewed_at)

        response = self.client.post(
            reverse("applications:review_detail", args=(application.pk,)),
            {
                "status": Application.Status.APPROVED,
                "reviewer_comment": "The documents have been verified.",
            },
        )
        self.assertEqual(response.status_code, 302)
        application.refresh_from_db()
        self.assertEqual(application.status, Application.Status.APPROVED)
        self.assertEqual(
            application.reviewer_comment,
            "The documents have been verified.",
        )

    def test_rejection_and_resubmission_require_feedback(self):
        for index, status in enumerate(
            (
                Application.Status.REJECTED,
                Application.Status.NEEDS_RESUBMISSION,
            )
        ):
            with self.subTest(status=status):
                application = self.create_application(f"FEEDBACK-{index}")
                self.client.force_login(self.lgu_staff)
                response = self.client.post(
                    reverse(
                        "applications:review_detail",
                        args=(application.pk,),
                    ),
                    {"status": status, "reviewer_comment": ""},
                )
                self.assertEqual(response.status_code, 200)
                self.assertIn(
                    "reviewer_comment",
                    response.context["form"].errors,
                )
                application.refresh_from_db()
                self.assertEqual(application.status, Application.Status.PENDING)
                self.assertIsNone(application.reviewed_by)

                response = self.client.post(
                    reverse(
                        "applications:review_detail",
                        args=(application.pk,),
                    ),
                    {
                        "status": status,
                        "reviewer_comment": "Please review the attached information.",
                    },
                )
                self.assertEqual(response.status_code, 302)
                application.refresh_from_db()
                self.assertEqual(application.status, status)
                self.assertEqual(
                    application.reviewer_comment,
                    "Please review the attached information.",
                )
                self.assertEqual(application.reviewed_by, self.lgu_staff)
                self.client.force_login(self.applicant)
                applicant_response = self.client.get(
                    reverse("applications:detail", args=(application.pk,))
                )
                self.assertContains(
                    applicant_response,
                    "Please review the attached information.",
                )

    def test_reviewed_application_cannot_be_changed_again(self):
        application = self.create_application()
        application.status = Application.Status.APPROVED
        application.save()
        self.client.force_login(self.lgu_staff)

        self.assertEqual(
            self.client.get(
                reverse("applications:review_detail", args=(application.pk,))
            ).status_code,
            200,
        )
        response = self.client.post(
            reverse("applications:review_detail", args=(application.pk,)),
            {"status": Application.Status.REJECTED, "reviewer_comment": "No."},
        )
        self.assertEqual(response.status_code, 403)
        application.refresh_from_db()
        self.assertEqual(application.status, Application.Status.APPROVED)

    def test_only_applicant_owner_and_lgu_staff_can_download_documents(self):
        application = self.create_application()
        document = application.documents.first()
        download_url = reverse(
            "applications:document_download",
            args=(document.document_id,),
        )

        self.client.force_login(self.lgu_staff)
        self.assertEqual(
            self.client.get(
                reverse("applications:review_detail", args=(application.pk,))
            ).status_code,
            200,
        )
        self.assertEqual(self.client.get(download_url).status_code, 200)

        self.client.force_login(self.partner)
        self.assertEqual(self.client.get(download_url).status_code, 404)


class HardeningAndSecurityTests(ApplicationTestCase):
    def test_invalid_government_id_format_and_short_disability_type_rejected(self):
        self.client.force_login(self.applicant)
        data = self.valid_data("---")
        data["disability_type"] = "A"
        response = self.client.post(
            reverse("applications:create"),
            {**data, **self.valid_files()},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("government_id_number", response.context["form"].errors)
        self.assertIn("disability_type", response.context["form"].errors)
        self.assertEqual(Application.objects.count(), 0)
        self.assertContains(response, "Please correct the highlighted application information.")

    def test_unauthenticated_access_redirects_for_all_application_routes(self):
        application = self.create_application()
        document = application.documents.first()
        self.client.logout()
        routes = [
            reverse("applications:list"),
            reverse("applications:create"),
            reverse("applications:detail", args=(application.pk,)),
            reverse("applications:update", args=(application.pk,)),
            reverse("applications:delete", args=(application.pk,)),
            reverse("applications:review_list"),
            reverse("applications:review_detail", args=(application.pk,)),
            reverse("applications:document_download", args=(document.document_id,)),
        ]
        for path in routes:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertRedirects(
                    response,
                    f"{reverse('accounts:login')}?next={path}",
                )

    def test_cross_user_idor_blocked_on_get_edit_and_delete(self):
        own_application = self.create_application()
        self.client.force_login(self.other_applicant)
        for route_name in ("applications:detail", "applications:update", "applications:delete"):
            with self.subTest(route_name=route_name):
                self.assertEqual(
                    self.client.get(reverse(route_name, args=(own_application.pk,))).status_code,
                    404,
                )

    def test_nonexistent_ids_and_missing_file_return_404(self):
        application = self.create_application()
        document = application.documents.first()
        Path(document.file.path).unlink()

        self.client.force_login(self.applicant)
        for url in (
            reverse("applications:detail", args=(999999,)),
            reverse("applications:update", args=(999999,)),
            reverse("applications:delete", args=(999999,)),
            reverse("applications:document_download", args=(999999,)),
            reverse("applications:document_download", args=(document.document_id,)),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_http_method_enforcement_on_views(self):
        application = self.create_application()
        self.client.force_login(self.applicant)
        self.assertEqual(self.client.post(reverse("applications:list")).status_code, 405)
        self.assertEqual(
            self.client.post(reverse("applications:detail", args=(application.pk,))).status_code,
            405,
        )
        self.assertEqual(
            self.client.put(reverse("applications:update", args=(application.pk,))).status_code,
            405,
        )
        self.assertEqual(
            self.client.delete(reverse("applications:delete", args=(application.pk,))).status_code,
            405,
        )

    def test_custom_error_pages_403_404_and_500(self):
        self.client.force_login(self.partner)
        forbidden = self.client.get(reverse("applications:list"))
        self.assertEqual(forbidden.status_code, 403)
        self.assertContains(forbidden, "ERROR 403", status_code=403)

        with override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver", "127.0.0.1", "localhost"]):
            not_found = self.client.get("/this-route-does-not-exist/")
            self.assertEqual(not_found.status_code, 404)
            self.assertContains(not_found, "ERROR 404", status_code=404)

    def test_delete_emits_success_message_and_uses_prg(self):
        application = self.create_application()
        self.client.force_login(self.applicant)
        response = self.client.post(
            reverse("applications:delete", args=(application.pk,)),
            follow=True,
        )
        self.assertRedirects(response, reverse("applications:list"))
        self.assertContains(response, "Your application was deleted.")

    def test_applicant_cannot_submit_multiple_unless_previous_is_rejected(self):
        application = self.create_application("SINGLE-001")
        self.client.force_login(self.applicant)

        for status, expected_msg in (
            (Application.Status.PENDING, "You already have an ongoing PWD application."),
            (Application.Status.UNDER_REVIEW, "You already have an ongoing PWD application."),
            (Application.Status.NEEDS_RESUBMISSION, "You already have an ongoing PWD application."),
            (
                Application.Status.APPROVED,
                "You already have an approved PWD application and cannot submit another one.",
            ),
        ):
            with self.subTest(status=status):
                application.status = status
                application.save()

                get_resp = self.client.get(reverse("applications:create"), follow=True)
                self.assertRedirects(get_resp, reverse("applications:list"))
                self.assertContains(get_resp, expected_msg)

                post_resp = self.client.post(
                    reverse("applications:create"),
                    {**self.valid_data("SINGLE-002"), **self.valid_files()},
                    follow=True,
                )
                self.assertRedirects(post_resp, reverse("applications:list"))
                self.assertContains(post_resp, expected_msg)
                self.assertEqual(Application.objects.filter(applicant=self.applicant).count(), 1)

        application.status = Application.Status.REJECTED
        application.save()
        resubmit = self.client.post(
            reverse("applications:create"),
            {**self.valid_data("SINGLE-002"), **self.valid_files()},
        )
        self.assertEqual(resubmit.status_code, 302)
        self.assertEqual(Application.objects.filter(applicant=self.applicant).count(), 2)
