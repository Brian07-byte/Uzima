from django.apps import AppConfig


class RiskPredictionsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "risk_predictions"

    def ready(self):
        import risk_predictions.signals  # noqa: F401
