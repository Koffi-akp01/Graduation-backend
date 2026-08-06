import os
from datetime import datetime, timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.pdfgen import canvas


# ─────────────────────────────────────────────────────────────────────────────
# GÉNÉRATION DU PROCÈS-VERBAL PDF  (inchangé)
# ─────────────────────────────────────────────────────────────────────────────

def generer_proces_verbal(evaluation):
    """Génère un procès-verbal PDF pour une évaluation validée."""
    soutenance = evaluation.soutenance
    etudiant   = soutenance.etudiant

    pv_dir = os.path.join(settings.MEDIA_ROOT, 'pvs', str(datetime.now().year))
    os.makedirs(pv_dir, exist_ok=True)

    filename = f"PV_{etudiant.matricule}_{soutenance.date_soutenance.strftime('%Y%m%d_%H%M')}.pdf"
    filepath = os.path.join(pv_dir, filename)

    c = canvas.Canvas(filepath, pagesize=A4)
    width, height = A4

    # EN-TÊTE
    c.setFont("Helvetica-Bold", 16)
    c.drawString(2*cm, height - 2*cm, "PROCÈS-VERBAL DE SOUTENANCE")
    c.setFont("Helvetica", 10)
    c.drawString(2*cm, height - 3*cm,
                 f"Date de soutenance : {soutenance.date_soutenance.strftime('%d/%m/%Y à %H:%M')}")
    c.drawString(2*cm, height - 3.5*cm,
                 f"Salle : {soutenance.salle.nom if soutenance.salle else 'Non définie'}")
    if soutenance.lien_meet:
        c.drawString(2*cm, height - 4*cm, f"Lien visio : {soutenance.lien_meet}")

    # IDENTITÉ ÉTUDIANT
    y = height - 6*cm
    c.setFont("Helvetica-Bold", 12)
    c.drawString(2*cm, y, "IDENTITÉ DE L'ÉTUDIANT")
    y -= 0.6*cm
    c.setFont("Helvetica", 11)
    c.drawString(2*cm, y, f"Nom complet : {etudiant.user.get_full_name()}"); y -= 0.5*cm
    c.drawString(2*cm, y, f"Matricule : {etudiant.matricule}"); y -= 0.5*cm
    c.drawString(2*cm, y,
                 f"Filière : {etudiant.filiere.nom if etudiant.filiere else 'Non définie'}")
    if etudiant.filiere:
        y -= 0.5*cm
        c.drawString(2*cm, y, f"Niveau : {etudiant.filiere.get_niveau_display()}")

    # THÈME
    y -= 0.8*cm
    c.setFont("Helvetica-Bold", 12)
    c.drawString(2*cm, y, "THÈME DE LA SOUTENANCE"); y -= 0.6*cm
    c.setFont("Helvetica", 11)
    theme = soutenance.theme
    c.drawString(2*cm, y, f"Titre : {theme.titre}"); y -= 0.5*cm
    desc = theme.description[:150] + ("..." if len(theme.description) > 150 else "")
    c.drawString(2*cm, y, f"Description : {desc}")

    # COMPOSITION DU JURY
    y -= 1.2*cm
    c.setFont("Helvetica-Bold", 12)
    c.drawString(2*cm, y, "COMPOSITION DU JURY"); y -= 0.6*cm
    c.setFont("Helvetica", 11)
    c.drawString(2*cm, y,
                 f"Président : {soutenance.president.get_full_name()}"); y -= 0.5*cm
    c.drawString(2*cm, y,
                 f"Examinateur : {soutenance.examinateur.get_full_name()}"); y -= 0.5*cm
    c.drawString(2*cm, y,
                 f"Directeur de mémoire : {soutenance.directeur_memoire.get_full_name()}")

    # NOTES
    y -= 1.2*cm
    c.setFont("Helvetica-Bold", 12)
    c.drawString(2*cm, y, "NOTES ATTRIBUÉES"); y -= 0.6*cm
    c.setFont("Helvetica", 11)
    c.drawString(2*cm, y,
                 f"Présentation : {evaluation.note_presentation} / 20"); y -= 0.5*cm
    c.drawString(2*cm, y,
                 f"Maîtrise du sujet : {evaluation.note_maitrise} / 20"); y -= 0.5*cm
    c.drawString(2*cm, y,
                 f"Qualité du mémoire : {evaluation.note_memoire} / 20"); y -= 0.5*cm
    c.drawString(2*cm, y,
                 f"Réponses aux questions : {evaluation.note_reponses} / 20")
    y -= 0.8*cm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(2*cm, y, f"Note finale : {evaluation.note_finale:.2f} / 20"); y -= 0.5*cm
    c.drawString(2*cm, y, f"Mention : {evaluation.mention}")

    # REMARQUES
    if evaluation.remarques_jury:
        y -= 1*cm
        c.setFont("Helvetica-Bold", 11)
        c.drawString(2*cm, y, "REMARQUES DU JURY"); y -= 0.5*cm
        c.setFont("Helvetica", 10)
        remarques = evaluation.remarques_jury
        lignes = []
        while len(remarques) > 80:
            lignes.append(remarques[:80])
            remarques = remarques[80:]
        lignes.append(remarques)
        for ligne in lignes:
            c.drawString(2*cm, y, ligne); y -= 0.4*cm

    # SIGNATURES
    y = 5*cm
    c.setFont("Helvetica", 10)
    c.drawString(2*cm, y, "Signatures électroniques :"); y -= 0.8*cm
    c.line(2*cm,  y, 6*cm,  y); c.drawString(2*cm,  y - 0.4*cm, "Président")
    c.line(8*cm,  y, 12*cm, y); c.drawString(8*cm,  y - 0.4*cm, "Examinateur")
    c.line(14*cm, y, 18*cm, y); c.drawString(14*cm, y - 0.4*cm, "Directeur")

    # PIED DE PAGE
    c.setFont("Helvetica", 8)
    c.drawString(2*cm, 1.5*cm,
                 f"Document généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')} - IPNET")
    c.save()

    relative_path = os.path.join('pvs', str(datetime.now().year), filename)
    evaluation.pv_genere = relative_path
    evaluation.save(update_fields=['pv_genere'])

    return relative_path


# ─────────────────────────────────────────────────────────────────────────────
# ALGORITHME DE PLANIFICATION AUTOMATIQUE
# ─────────────────────────────────────────────────────────────────────────────

def _est_disponible(membre, creneau, occupes):
    """
    Vérifie qu'un membre du jury (User) est disponible sur le créneau donné.

    Deux vérifications :
    1. Pas d'Indisponibilite enregistrée en BDD qui chevauche le créneau.
    2. Pas déjà affecté à une autre soutenance sur ce créneau (dans 'occupes').

    Args:
        membre  : instance User
        creneau : datetime — heure de début de la soutenance (durée = 1h)
        occupes : dict {user_id: set(datetimes)} — créneaux déjà pris dans cette session

    Returns:
        bool
    """
    from .models import Indisponibilite

    fin = creneau + timedelta(hours=1)

    # Vérification Indisponibilite BDD
    if Indisponibilite.objects.filter(
        utilisateur=membre,
        date_debut__lt=fin,
        date_fin__gt=creneau,
    ).exists():
        return False

    # Vérification affectation dans la session en cours
    if creneau in occupes.get(membre.id, set()):
        return False

    return True


def _salle_disponible(salle, creneau, salles_occupees):
    """
    Vérifie qu'une salle est libre sur le créneau donné.

    Deux vérifications :
    1. Pas d'Indisponibilite salle en BDD.
    2. Pas déjà réservée dans cette session (dans 'salles_occupees').

    Args:
        salle          : instance Salle
        creneau        : datetime
        salles_occupees: dict {salle_id: set(datetimes)}

    Returns:
        bool
    """
    from .models import Indisponibilite

    fin = creneau + timedelta(hours=1)

    # Indisponibilite BDD
    if Indisponibilite.objects.filter(
        salle=salle,
        date_debut__lt=fin,
        date_fin__gt=creneau,
    ).exists():
        return False

    # Réservation dans la session en cours
    if creneau in salles_occupees.get(salle.id, set()):
        return False

    return True


def _trouver_jury(etudiant, creneau, presidents, examinateurs, occupes, est_master):
    """
    Cherche un couple (président, examinateur) disponible sur le créneau.

    Pour les Masters, les deux doivent avoir is_doctor=True.
    Le directeur de mémoire de l'étudiant est récupéré depuis ses affectations acceptées.

    Args:
        etudiant     : StudentProfile
        creneau      : datetime
        presidents   : QuerySet<User> — présidents disponibles
        examinateurs : QuerySet<User> — examinateurs disponibles
        occupes      : dict {user_id: set(datetimes)}
        est_master   : bool

    Returns:
        tuple (president, examinateur, directeur) ou (None, None, None)
    """
    from academic.models import AffectationDirecteur

    # Récupérer le directeur de mémoire accepté
    affectation = AffectationDirecteur.objects.filter(
        etudiant=etudiant, statut='ACCEPTE'
    ).select_related('directeur').first()

    if not affectation:
        return None, None, None

    directeur = affectation.directeur

    # Vérifier disponibilité du directeur
    if not _est_disponible(directeur, creneau, occupes):
        return None, None, None

    # Chercher un président disponible
    president_trouve = None
    for p in presidents:
        if est_master and not p.is_doctor:
            continue
        if p.id == directeur.id:
            continue
        if _est_disponible(p, creneau, occupes):
            president_trouve = p
            break

    if not president_trouve:
        return None, None, None

    # Chercher un examinateur disponible (différent du président et directeur)
    examinateur_trouve = None
    for e in examinateurs:
        if est_master and not e.is_doctor:
            continue
        if e.id in (directeur.id, president_trouve.id):
            continue
        if _est_disponible(e, creneau, occupes):
            examinateur_trouve = e
            break

    if not examinateur_trouve:
        return None, None, None

    return president_trouve, examinateur_trouve, directeur


@transaction.atomic
def planification_automatique(creneaux, session, salles=None, presidents=None, examinateurs=None):
    """
    Algorithme glouton de planification automatique des soutenances.

    Principes :
    - Parcourt les étudiants éligibles sans soutenance dans l'ordre FIFO
      (date de validation du thème).
    - Pour chaque étudiant, teste les créneaux dans l'ordre chronologique.
    - Pour chaque créneau, cherche une salle libre ET un jury valide.
    - Affecte dès qu'une combinaison valide est trouvée (glouton).
    - Si aucun créneau ne convient, place l'étudiant en liste d'attente.

    Args:
        creneaux     : list[datetime] — liste des créneaux disponibles (début de chaque soutenance)
        session      : str            — code session (ex: '7' pour juillet)
        salles       : QuerySet<Salle> ou None (toutes les salles disponibles si None)
        presidents   : QuerySet<User>  ou None (tous les présidents si None)
        examinateurs : QuerySet<User>  ou None (tous les examinateurs si None)

    Returns:
        dict {
            'planifiees'     : list[dict] — soutenances créées,
            'non_planifiees' : list[dict] — étudiants non planifiés avec motif,
            'total'          : int,
            'taux'           : float — pourcentage de planification,
        }
    """
    from accounts.models import User, Notification
    from academic.models import StudentProfile, ThemeSoutenance
    from .models import Soutenance, Salle

    # ── Chargement des ressources ─────────────────────────────────────────
    if salles is None:
        salles = list(Salle.objects.filter(est_disponible=True))
    else:
        salles = list(salles)

    if presidents is None:
        presidents = list(
            User.objects.filter(role='PRESIDENT_JURY', is_active=True)
                        .order_by('last_name')
        )
    else:
        presidents = list(presidents)

    if examinateurs is None:
        examinateurs = list(
            User.objects.filter(role='EXAMINER', is_active=True)
                        .order_by('last_name')
        )
    else:
        examinateurs = list(examinateurs)

    if not salles:
        return {
            'planifiees': [], 'non_planifiees': [],
            'total': 0, 'taux': 0.0,
            'erreur': 'Aucune salle disponible.'
        }

    if not presidents or not examinateurs:
        return {
            'planifiees': [], 'non_planifiees': [],
            'total': 0, 'taux': 0.0,
            'erreur': 'Membres du jury insuffisants (présidents ou examinateurs).'
        }

    # ── Étudiants éligibles sans soutenance ───────────────────────────────
    # Triés par date de validation du thème (FIFO — premier soumis, premier planifié)
    deja_planifies = Soutenance.objects.values_list('etudiant_id', flat=True)

    themes_valides = (
        ThemeSoutenance.objects
        .filter(statut='VALIDATED')
        .exclude(etudiant_id__in=deja_planifies)
        .select_related('etudiant', 'etudiant__user', 'etudiant__filiere')
        .order_by('date_soumission')   # FIFO
    )

    # Filtrer uniquement les étudiants vraiment éligibles
    candidats = []
    for theme in themes_valides:
        e = theme.etudiant
        if e.is_eligible:
            candidats.append((e, theme))

    if not candidats:
        return {
            'planifiees': [], 'non_planifiees': [],
            'total': 0, 'taux': 0.0,
            'info': 'Aucun étudiant éligible sans soutenance planifiée.'
        }

    # ── Structures de suivi des affectations (mémoire locale) ─────────────
    # occupes[user_id] = set de créneaux déjà pris pour ce membre de jury
    occupes = {}
    # salles_occupees[salle_id] = set de créneaux déjà pris pour cette salle
    salles_occupees = {}

    planifiees     = []
    non_planifiees = []

    # ── Boucle principale — glouton ───────────────────────────────────────
    for etudiant, theme in candidats:
        filiere    = etudiant.filiere_effective
        est_master = filiere.niveau == 'MASTER' if filiere else False
        affecte    = False

        for creneau in creneaux:

            # 1. Chercher une salle libre
            salle_trouvee = None
            for salle in salles:
                if _salle_disponible(salle, creneau, salles_occupees):
                    salle_trouvee = salle
                    break

            if not salle_trouvee:
                continue   # Aucune salle libre à ce créneau → créneau suivant

            # 2. Chercher un jury valide
            president, examinateur, directeur = _trouver_jury(
                etudiant, creneau, presidents, examinateurs, occupes, est_master
            )

            if not (president and examinateur and directeur):
                continue   # Jury introuvable à ce créneau → créneau suivant

            # 3. Tout est OK — créer la soutenance
            try:
                soutenance = Soutenance(
                    etudiant=etudiant,
                    theme=theme,
                    salle=salle_trouvee,
                    date_soutenance=creneau,
                    session=session,
                    president=president,
                    examinateur=examinateur,
                    directeur_memoire=directeur,
                )
                # full_clean() déclenche toutes les vérifications du modèle
                soutenance.full_clean()
                soutenance.save()

                # Marquer les ressources comme occupées (en mémoire)
                occupes.setdefault(president.id,    set()).add(creneau)
                occupes.setdefault(examinateur.id,  set()).add(creneau)
                occupes.setdefault(directeur.id,    set()).add(creneau)
                salles_occupees.setdefault(salle_trouvee.id, set()).add(creneau)

                # Notifications
                _notifier_planification(soutenance)

                planifiees.append({
                    'etudiant'    : etudiant.user.get_full_name(),
                    'matricule'   : etudiant.matricule,
                    'theme'       : theme.titre,
                    'date'        : creneau.strftime('%d/%m/%Y à %H:%M'),
                    'salle'       : salle_trouvee.nom,
                    'president'   : president.get_full_name(),
                    'examinateur' : examinateur.get_full_name(),
                    'directeur'   : directeur.get_full_name(),
                    'soutenance_id': soutenance.id,
                })
                affecte = True
                break   # Étudiant planifié → passer au suivant

            except Exception as exc:
                # Si full_clean() échoue malgré nos vérifications (cas rare),
                # on continue vers le créneau suivant sans bloquer tout l'algo.
                continue

        if not affecte:
            # Diagnostiquer le motif de blocage
            motif = _diagnostiquer_blocage(etudiant, creneaux, salles, presidents,
                                           examinateurs, est_master)
            non_planifiees.append({
                'etudiant' : etudiant.user.get_full_name(),
                'matricule': etudiant.matricule,
                'motif'    : motif,
            })

    total = len(planifiees) + len(non_planifiees)
    taux  = round((len(planifiees) / total * 100), 1) if total > 0 else 0.0

    return {
        'planifiees'     : planifiees,
        'non_planifiees' : non_planifiees,
        'total'          : total,
        'taux'           : taux,
    }


def _notifier_planification(soutenance):
    """Envoie les notifications à tous les membres impliqués dans la soutenance."""
    from accounts.models import Notification

    etudiant_nom = soutenance.etudiant.user.get_full_name()
    date_str     = soutenance.date_soutenance.strftime('%d/%m/%Y à %H:%M')
    salle_str    = soutenance.salle.nom if soutenance.salle else 'à définir'

    membres = [
        (soutenance.president,        'Président du jury',    '/jury/notation'),
        (soutenance.examinateur,      'Examinateur',          '/jury/notation'),
        (soutenance.directeur_memoire,'Directeur de mémoire', '/directeur/suivi'),
    ]
    for membre, role, lien in membres:
        if membre:
            Notification.objects.create(
                destinataire=membre,
                titre=f'[Planification auto] Soutenance — {etudiant_nom}',
                message=(
                    f"Vous êtes {role} pour la soutenance de {etudiant_nom}.\n"
                    f"Date : {date_str}\nSalle : {salle_str}"
                ),
                type_notif='SOUTENANCE',
                lien=lien,
            )

    Notification.objects.create(
        destinataire=soutenance.etudiant.user,
        titre=f'Soutenance planifiée — {date_str}',
        message=(
            f"Votre soutenance a été planifiée automatiquement !\n"
            f"Date : {date_str}\nSalle : {salle_str}\n"
            f"Président : {soutenance.president.get_full_name()}\n"
            f"Examinateur : {soutenance.examinateur.get_full_name()}"
        ),
        type_notif='SOUTENANCE',
        lien='/etudiant',
    )


def _diagnostiquer_blocage(etudiant, creneaux, salles, presidents, examinateurs, est_master):
    """
    Analyse pourquoi un étudiant n'a pas pu être planifié.
    Retourne un message explicatif pour la liste d'attente.
    """
    from academic.models import AffectationDirecteur

    affectation = AffectationDirecteur.objects.filter(
        etudiant=etudiant, statut='ACCEPTE'
    ).first()

    if not affectation:
        return "Aucun directeur de mémoire accepté."

    if est_master:
        presidents_ok   = [p for p in presidents  if p.is_doctor]
        examinateurs_ok = [e for e in examinateurs if e.is_doctor]
        if len(presidents_ok) == 0:
            return "Aucun président docteur disponible pour ce niveau Master."
        if len(examinateurs_ok) == 0:
            return "Aucun examinateur docteur disponible pour ce niveau Master."

    if not salles:
        return "Aucune salle disponible sur les créneaux proposés."

    return (
        f"Aucun créneau compatible trouvé sur {len(creneaux)} créneau(x) proposé(s). "
        "Vérifier les disponibilités du jury et des salles."
    )
