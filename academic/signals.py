"""
Signaux académiques : affectations directeur, rattrapages.
Chaque signal crée une Notification en base ET envoie un email.
"""
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.core.mail import send_mail
from django.conf import settings


def _notifier(destinataire, titre, message, type_notif='INFO', lien=None):
    """Crée une Notification en base et envoie l'email correspondant."""
    from accounts.models import Notification
    Notification.objects.create(
        destinataire=destinataire,
        titre=titre,
        message=message,
        type_notif=type_notif,
        lien=lien,
    )
    if destinataire.email:
        send_mail(
            subject=f'[Graduation Plan] {titre}',
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[destinataire.email],
            fail_silently=True,
        )


# ── AffectationDirecteur ──────────────────────────────────────────────────

@receiver(post_save, sender='academic.AffectationDirecteur')
def on_affectation_created(sender, instance, created, **kwargs):
    from accounts.models import User

    if created:
        # Notifier tous les membres de la direction académique
        admins = User.objects.filter(role__in=['ADMIN_ACADEMIC', 'SYSADMIN'])
        etudiant_nom = instance.etudiant.user.get_full_name()
        directeur_nom = instance.directeur.get_full_name()
        for admin in admins:
            _notifier(
                admin,
                titre=f"Nouvelle demande d'affectation — {etudiant_nom}",
                message=(
                    f"L'étudiant {etudiant_nom} souhaite être encadré par {directeur_nom}.\n"
                    f"Veuillez valider ou refuser cette affectation."
                ),
                type_notif='AFFECTATION',
                lien='/direction/affectations',
            )

    elif instance.statut in ('ACCEPTE', 'REFUSE') and not created:
        etudiant_user = instance.etudiant.user
        directeur_user = instance.directeur

        if instance.statut == 'ACCEPTE':
            # Crée immédiatement les 9 étapes de suivi mémoire (étape 1 en
            # cours, le reste verrouillé) — sans attendre la première visite
            # d'une page qui les créerait paresseusement.
            from .models import creer_etapes_suivi
            creer_etapes_suivi(instance)

            # Email à l'étudiant
            _notifier(
                etudiant_user,
                titre="Votre affectation de directeur a été acceptée",
                message=(
                    f"Bonne nouvelle ! {directeur_user.get_full_name()} est votre directeur de mémoire.\n"
                    f"Vous pouvez maintenant suivre votre progression sur la plateforme."
                ),
                type_notif='AFFECTATION',
                lien='/etudiant',
            )
            # Email au directeur
            _notifier(
                directeur_user,
                titre=f"Nouvel étudiant affecté — {etudiant_user.get_full_name()}",
                message=(
                    f"Vous êtes désormais directeur de mémoire de {etudiant_user.get_full_name()}.\n"
                    f"Retrouvez cet étudiant dans votre espace de suivi."
                ),
                type_notif='AFFECTATION',
                lien='/directeur/suivi',
            )
        else:
            motif = instance.motif_refus or 'Aucun motif précisé.'
            _notifier(
                etudiant_user,
                titre="Votre demande d'affectation a été refusée",
                message=(
                    f"Votre demande auprès de {directeur_user.get_full_name()} a été refusée.\n"
                    f"Motif : {motif}\nVeuillez choisir un autre directeur."
                ),
                type_notif='AFFECTATION',
                lien='/etudiant',
            )


# ── Rattrapage ────────────────────────────────────────────────────────────

@receiver(post_save, sender='academic.Rattrapage')
def on_rattrapage_change(sender, instance, created, **kwargs):
    from accounts.models import User

    if created:
        # Notifier l'étudiant de la programmation
        _notifier(
            instance.etudiant.user,
            titre=f"Rattrapage programmé — {instance.ue.code_ue}",
            message=(
                f"Un rattrapage pour l'UE {instance.ue.libelle} est programmé le "
                f"{instance.date:%d/%m/%Y à %H:%M}.\n"
                f"Frais à régler : {instance.frais:,} FCFA."
            ),
            type_notif='RATTRAPAGE',
            lien='/etudiant',
        )
        return

    # Paiement soumis → notifier recouvrement
    if instance.statut == 'PAIEMENT_SOUMIS':
        recouvreurs = User.objects.filter(role='SERVICE_RECOUVREMENT')
        for r in recouvreurs:
            _notifier(
                r,
                titre=f"Paiement rattrapage à valider — {instance.etudiant.user.get_full_name()}",
                message=(
                    f"L'étudiant {instance.etudiant.user.get_full_name()} a soumis son paiement "
                    f"pour le rattrapage {instance.ue.code_ue}.\n"
                    f"Montant attendu : {instance.frais:,} FCFA."
                ),
                type_notif='PAIEMENT',
                lien='/recouvrement',
            )

    # Paiement validé par recouvrement → notifier service examen
    if instance.valide_par_recouvrement and instance.statut == 'PAIEMENT_SOUMIS':
        examinateurs = User.objects.filter(role='CHEF_SERVICE_EXAM')
        for ex in examinateurs:
            _notifier(
                ex,
                titre=f"Paiement rattrapage validé — {instance.etudiant.matricule}",
                message=(
                    f"Le service recouvrement a validé le paiement de "
                    f"{instance.etudiant.user.get_full_name()} pour {instance.ue.code_ue}.\n"
                    f"Vous pouvez autoriser sa présence."
                ),
                type_notif='PAIEMENT',
                lien='/examen/rattrapages',
            )

    # Autorisé → notifier étudiant
    if instance.statut == 'AUTORISE':
        _notifier(
            instance.etudiant.user,
            titre=f"Vous êtes autorisé au rattrapage {instance.ue.code_ue}",
            message=(
                f"Votre paiement a été validé. Vous êtes autorisé à passer le rattrapage "
                f"de {instance.ue.libelle} le {instance.date:%d/%m/%Y à %H:%M}.\n"
                f"Salle : {instance.salle or 'à confirmer'}."
            ),
            type_notif='RATTRAPAGE',
            lien='/etudiant',
        )
