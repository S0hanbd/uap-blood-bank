from django.apps import AppConfig


class DonorsConfig(AppConfig):
    name = 'donors'

    def ready(self):
        from . import signals
