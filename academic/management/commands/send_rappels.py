"""
Commande : python manage.py send_rappels

Envoie des notifications de rappel pour les rendez-vous confirmés
à venir dans 1 heure ou 30 minutes.

Planifier via Windows Task Scheduler ou cron (toutes les 5 min) :
    */5 * * * * python manage.py send_rappels
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from academic.models import RendezVous
from accounts.models import Notification


class Command(BaseCommand):
    help = 'Envoie les rappels de rendez-vous (1h et 30 min avant)'

    def handle(self, *args, **options):
        now   = timezone.now()
        count = 0

        # ── Rappel 1 heure ────────────────────────────────────────────────
        t1h_min = now + timedelta(minutes=45)
        t1h_max = now + timedelta(minutes=75)
        for rdv in RendezVous.objects.filter(
            statut='CONFIRME',
            date_heure__gte=t1h_min,
            date_heure__lte=t1h_max,
            rappel_1h_envoye=False,
        ).select_related('affectation__etudiant__user', 'affectation__directeur'):
            self._notifier(rdv, '1 heure')
            rdv.rappel_1h_envoye = True
            rdv.save(update_fields=['rappel_1h_envoye'])
            count += 1

        # ── Rappel 30 minutes ─────────────────────────────────────────────
        t30_min = now + timedelta(minutes=20)
        t30_max = now + timedelta(minutes=35)
        for rdv in RendezVous.objects.filter(
            statut='CONFIRME',
            date_heure__gte=t30_min,
            date_heure__lte=t30_max,
            rappel_30min_envoye=False,
        ).select_related('affectation__etudiant__user', 'affectation__directeur'):
            self._notifier(rdv, '30 minutes')
            rdv.rappel_30min_envoye = True
            rdv.save(update_fields=['rappel_30min_envoye'])
            count += 1

        self.stdout.write(self.style.SUCCESS(f'{count} rappel(s) envoyé(s).'))

    def _notifier(self, rdv, delai: str) -> None:
        aff          = rdv.affectation
        etudiant     = aff.etudiant.user
        directeur    = aff.directeur
        date_str     = rdv.date_heure.strftime('%d/%m/%Y à %H:%M')
        lieu         = rdv.lieu or 'salle non précisée'
        objet        = rdv.description or 'Rencontre directeur / étudiant'
        titre        = f'Rappel — rendez-vous dans {delai}'
        message      = f'Rendez-vous dans {delai} : {objet}\nDate : {date_str}\nLieu : {lieu}'

        for user, lien in [
            (etudiant,  f'/chat/{aff.id}'),
            (directeur, '/directeur/planning'),
        ]:
            Notification.objects.create(
                destinataire=user,
                titre=titre,
                message=message,
                type_notif='RENDEZ_VOUS',
                lien=lien,
            )
            if user.email:
                from django.core.mail import send_mail
                from django.conf import settings
                send_mail(
                    subject=f'[Graduation Plan] {titre}',
                    message=message,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[user.email],
                    fail_silently=True,
                )
