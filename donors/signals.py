from django.db.models import Max
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Donation, DonorProfile


@receiver(post_save, sender=Donation)
@receiver(post_delete, sender=Donation)
def update_last_donation_date(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return

    latest_date = Donation.objects.filter(
        donor_id=instance.donor_id,
    ).aggregate(latest=Max('date'))['latest']
    DonorProfile.objects.filter(pk=instance.donor_id).update(
        last_donation_date=latest_date,
    )