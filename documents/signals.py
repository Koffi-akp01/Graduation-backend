"""
Signaux documents : notifie l'étudiant quand une annotation est posée sur son mémoire.
"""
from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender='documents.AnnotationDocument')
def on_annotation_created(sender, instance, created, **kwargs):
    if not created:
        return
    from accounts.models import Notification
    from django.core.mail import send_mail
    from django.conf import settings

    etudiant_user = instance.document.etudiant.user
    annotateur = instance.annotateur
    titre = f"Nouvelle annotation de {annotateur.get_full_name()} — p.{instance.page}"
    message = (
        f"{annotateur.get_full_name()} a annoté votre mémoire (page {instance.page}) :\n"
        f"« {instance.texte[:200]} »"
    )
    Notification.objects.create(
        destinataire=etudiant_user,
        titre=titre,
        message=message,
        type_notif='ANNOTATION',
        lien='/etudiant/memoire',
    )
    if etudiant_user.email:
        send_mail(
            subject=f'[Graduation Plan] {titre}',
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[etudiant_user.email],
            fail_silently=True,
        )
