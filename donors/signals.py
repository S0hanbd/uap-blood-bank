from django.db.models import Max, QuerySet
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Donation, DonorProfile


@receiver(post_save, sender=Donation)
@receiver(post_delete, sender=Donation)
def update_last_donation_date(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    # When a whole donor or account is deleted there is no date left to update,
    # and doing it once per donation made large histories slow to delete.
    origin = kwargs.get('origin')
    if origin is not None:
        origin_model = origin.model if isinstance(origin, QuerySet) else type(origin)
        if origin_model is not Donation:
            return

    latest_date = Donation.objects.filter(
        donor_id=instance.donor_id,
    ).aggregate(latest=Max('date'))['latest']
    DonorProfile.objects.filter(pk=instance.donor_id).update(
        last_donation_date=latest_date,
    )