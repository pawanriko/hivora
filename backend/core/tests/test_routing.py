from django.test import SimpleTestCase

from core.routing import approval_actions, route


class RoutingTests(SimpleTestCase):
    def test_maintenance_goals_require_implementation_and_review(self):
        for goal in (
            "Fix a React UI for a BCA exam app",
            "Design a UI and fix the website",
            "Patch the Django API",
            "Build a React flashcard tool for my BCA exam",
        ):
            with self.subTest(goal=goal):
                self.assertIn("code-builder", route(goal))

    def test_coordinated_prohibitions_are_never_proposed(self):
        for goal, suggestion in (
            ("Do not post, deploy or push", "Post, deploy and push"),
            ("Never push or deploy", "Push and deploy"),
            ("No push or deployment", "Push and deploy"),
            ("No spending or purchases", "Spend and purchase"),
            ("Build it without posting or spending money", "Post and spend"),
        ):
            with self.subTest(goal=goal):
                self.assertEqual(
                    approval_actions(goal, [suggestion]), ["Accept the proposed plan"]
                )

    def test_http_post_and_push_notifications_do_not_request_external_actions(self):
        self.assertEqual(
            approval_actions(
                "Build a Django API with a POST /runs/ endpoint and push notifications"
            ),
            ["Accept the proposed plan"],
        )

    def test_positive_actions_survive_unrelated_negation(self):
        self.assertIn(
            "Deploy the project", approval_actions("No paid services and deploy free")
        )
        self.assertIn(
            "Deploy the project",
            approval_actions("Build it and deploy without pushing"),
        )
        self.assertNotIn(
            "Push changes to the Git remote",
            approval_actions("Build it and deploy without pushing"),
        )
