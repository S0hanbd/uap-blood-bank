from django.db import migrations

CSE = 'Computer Science and Engineering (CSE)'
CE = 'Civil Engineering (CE)'
EEE = 'Electrical and Electronic Engineering (EEE)'
LAW = 'Law and Human Rights'
BBA = 'Business Administration'

# free text typed before the department list existed, lowercased
OLD_NAMES = {
    'cse': CSE, 'computer science': CSE, 'computer science and engineering': CSE,
    'ce': CE, 'civil': CE, 'civil engineering': CE,
    'eee': EEE, 'electrical and electronic engineering': EEE,
    'architecture': 'Architecture',
    'bba': BBA, 'business administration': BBA,
    'english': 'English',
    'law': LAW, 'law and human rights': LAW,
    'pharmacy': 'Pharmacy',
}


def convert(apps, schema_editor):
    """Unknown names are kept; those donors pick a department the next time they save."""
    DonorProfile = apps.get_model('donors', 'DonorProfile')
    for pk, department in DonorProfile.objects.values_list('pk', 'department'):
        new = OLD_NAMES.get(department.strip().lower())
        if new and new != department:
            DonorProfile.objects.filter(pk=pk).update(department=new)


class Migration(migrations.Migration):

    dependencies = [
        ('donors', '0014_departments_and_fewer_questions'),
    ]

    operations = [
        migrations.RunPython(convert, migrations.RunPython.noop),
    ]
