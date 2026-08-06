from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.validators import MinValueValidator, MaxValueValidator


class Filiere(models.Model):
    LEVEL_CHOICES = [('LICENCE', 'Licence'), ('MASTER', 'Master')]

    nom = models.CharField(max_length=100, verbose_name="Nom de la filiere")
    code = models.CharField(max_length=10, unique=True)  # Ex: GL, SRI, BI
    niveau = models.CharField(max_length=10, choices=LEVEL_CHOICES)

    def __str__(self):
        return f"{self.code} - {self.get_niveau_display()}"


class UniteEnseignement(models.Model):
    filiere          = models.ForeignKey(Filiere, on_delete=models.CASCADE, related_name="ue_list")
    libelle          = models.CharField(max_length=200)
    code_ue          = models.CharField(max_length=20)
    credits_ects     = models.IntegerField(default=6)
    semestre         = models.IntegerField(default=1, verbose_name="Semestre")
    est_informatique = models.BooleanField(default=True, verbose_name="Matière informatique")

    class Meta:
        ordering        = ['semestre', 'code_ue']
        unique_together = [('filiere', 'code_ue')]

    def __str__(self):
        return f"[{self.code_ue}] {self.libelle}"


class StudentProfile(models.Model):
    # Lien vers l'utilisateur cree dans le module 'accounts'
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        limit_choices_to={'role': 'STUDENT'},
        related_name="student_data"
    )
    FILIERE_CHOICES = [
        ('GL',   'Génie Logiciel'),
        ('CS',   'Cybersécurité'),
        ('RSS',  'Réseaux Systèmes Sécurité'),
        ('DWM',  'Développement Web et Mobile'),
        ('WDIG', 'Web Design Infographie Multimédia'),
    ]

    filiere = models.ForeignKey(Filiere, on_delete=models.SET_NULL, null=True, blank=True)
    filiere_choisie = models.CharField(
        max_length=10, choices=FILIERE_CHOICES, blank=True, default='',
        verbose_name="Filière choisie"
    )
    matricule       = models.CharField(max_length=20, unique=True)
    annee_formation = models.CharField(max_length=20, blank=True, null=True, verbose_name="Année de formation")

    # Regle 2 : Statut de paiement (100k ou 150k)
    has_paid_fees = models.BooleanField(default=False, verbose_name="Frais de soutenance payes")
    date_paiement = models.DateField(null=True, blank=True)

    # Regle 1 : Validation des UE
    # On utilise une relation Many-to-Many pour lister les UE validees
    ue_validees = models.ManyToManyField(UniteEnseignement, blank=True, related_name="students_who_passed")

    @property
    def filiere_effective(self):
        """Retourne l'objet Filiere, en priorité filiere FK puis filiere_choisie."""
        if self.filiere_id:
            return self.filiere
        if self.filiere_choisie:
            return Filiere.objects.filter(code=self.filiere_choisie).first()
        return None

    @property
    def is_eligible(self):
        """
        Vérifie toutes les conditions d'éligibilité à la soutenance.
        Règles métier IPNET :
          1. Toutes les UE de la filière validées
          2. Frais de soutenance payés
          3. Thème validé par la direction ET vérifié anti-plagiat + IA
          4. Directeur de mémoire accepté
        """
        # 1. UE
        f = self.filiere_effective
        total_ue = UniteEnseignement.objects.filter(filiere=f).count() if f else 0
        if self.ue_validees.count() < total_ue:
            return False

        # 2. Paiement
        if not self.has_paid_fees:
            return False

        # 3. Thème validé + plagiat vérifié
        theme = ThemeSoutenance.objects.filter(
            etudiant=self, statut='VALIDATED'
        ).first()
        if not theme:
            return False
        if not (theme.verifie_plagiat and theme.verifie_ia):
            return False

        # 4. Directeur accepté
        if not AffectationDirecteur.objects.filter(
            etudiant=self, statut='ACCEPTE'
        ).exists():
            return False

        return True

    def verifier_conformite_dossier(self):
        """
        Retourne la liste des erreurs bloquant la soutenance.
        Utilisé dans SoutenanceViewSet.perform_create() et
        l'algorithme de planification automatique.
        """
        erreurs = []

        # 1. UE
        f = self.filiere_effective
        total_ue = UniteEnseignement.objects.filter(filiere=f).count() if f else 0
        if self.ue_validees.count() < total_ue:
            erreurs.append(
                f"Toutes les UE ne sont pas validées "
                f"({self.ue_validees.count()}/{total_ue})."
            )

        # 2. Paiement
        if not self.has_paid_fees:
            erreurs.append("Frais de soutenance non soldés.")

        # 3. Thème
        theme = ThemeSoutenance.objects.filter(
            etudiant=self, statut='VALIDATED'
        ).first()
        if not theme:
            erreurs.append("Thème non validé par la direction académique.")
        else:
            if not theme.verifie_plagiat:
                erreurs.append("Vérification anti-plagiat non effectuée.")
            if not theme.verifie_ia:
                erreurs.append("Vérification anti-IA non effectuée.")

        # 4. Directeur accepté
        if not AffectationDirecteur.objects.filter(
            etudiant=self, statut='ACCEPTE'
        ).exists():
            erreurs.append("Aucun directeur de mémoire accepté.")

        return erreurs

    def __str__(self):
        return f"{self.user.get_full_name()} - {self.matricule}"


class ThemeSoutenance(models.Model):
    STATUS_CHOICES = [
        ('PENDING',   'En attente'),
        ('VALIDATED', 'Valide (OK)'),
        ('REJECTED',  'Rejete/A modifier'),
        ('BLOCKED',   'Bloqué — non conforme'),
    ]

    etudiant = models.ForeignKey(StudentProfile, on_delete=models.CASCADE)
    titre = models.CharField(max_length=255, verbose_name="Thème proposé")
    description = models.TextField(verbose_name="Problématique et Objectifs")
    domaine = models.CharField(max_length=20, blank=True, null=True, verbose_name="Domaine technologique")
    
    examinateur_assigne = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True, blank=True,
        limit_choices_to={'role__in': ['INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'EXAMINER']},
        related_name="themes_to_review"
    )

    statut = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    remarques_examinateur = models.TextField(blank=True, null=True)
    date_soumission = models.DateTimeField(auto_now_add=True)
    
    # ✅ NOUVEAUX CHAMPS - Anti-fraude et anti-IA
    verifie_plagiat = models.BooleanField(default=False, verbose_name="Vérification anti-plagiat effectuée")
    verifie_ia = models.BooleanField(default=False, verbose_name="Vérification anti-IA effectuée")
    date_verification = models.DateTimeField(null=True, blank=True, verbose_name="Date de vérification")
    verifie_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={'role__in': ['CHEF_SERVICE_EXAM', 'ADMIN_ACADEMIC', 'SYSADMIN']},
        related_name="verifications_effectuees"
    )
    rapport_verification = models.FileField(upload_to='verifications/%Y/%m/', null=True, blank=True)
    commentaire_verification = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"{self.etudiant.user.last_name} : {self.titre[:30]}..."

    
    @property
    def est_verifie(self):
        """Vérifie si le mémoire a passé toutes les vérifications"""
        return self.verifie_plagiat and self.verifie_ia
    
    def marquer_verifie(self, utilisateur, plagiat_ok=True, ia_ok=True, commentaire=None, rapport=None):
        """Marque le thème/mémoire comme vérifié"""
        self.verifie_plagiat = plagiat_ok
        self.verifie_ia = ia_ok
        self.date_verification = timezone.now()
        self.verifie_par = utilisateur
        if commentaire:
            self.commentaire_verification = commentaire
        if rapport:
            self.rapport_verification = rapport
        self.save()


# ══════════════════════════════════════════════════════════════════════════
# AFFECTATION DIRECTEUR DE MÉMOIRE
# ══════════════════════════════════════════════════════════════════════════

class AffectationDirecteur(models.Model):
    STATUT_CHOICES = [
        ('EN_ATTENTE', 'En attente de validation'),
        ('ACCEPTE',    'Accepté'),
        ('REFUSE',     'Refusé'),
    ]

    etudiant  = models.ForeignKey(
        StudentProfile, on_delete=models.CASCADE, related_name='affectations'
    )
    directeur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='affectations_directeur',
        limit_choices_to={'role__in': ['INTERNAL_TRAINER', 'EXTERNAL_TRAINER']},
    )
    statut       = models.CharField(max_length=20, choices=STATUT_CHOICES, default='EN_ATTENTE')
    date_demande = models.DateTimeField(auto_now_add=True)
    date_decision = models.DateTimeField(null=True, blank=True)
    decide_par   = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name='decisions_affectation',
        limit_choices_to={'role__in': ['ADMIN_ACADEMIC', 'SYSADMIN']},
    )
    motif_refus         = models.TextField(blank=True, null=True)
    motif_reattribution = models.TextField(blank=True, default='')

    class Meta:
        ordering            = ['-date_demande']
        verbose_name        = "Affectation Directeur"
        verbose_name_plural = "Affectations Directeurs"

    def __str__(self):
        return f"{self.etudiant} → {self.directeur.get_full_name()} [{self.statut}]"


# ══════════════════════════════════════════════════════════════════════════
# NOTES UE  (par étudiant, par UE)
# ══════════════════════════════════════════════════════════════════════════

class NoteEtudiant(models.Model):
    STATUT_CHOICES = [
        ('VALIDE',     'Validé'),
        ('ECHOUE',     'Échoué'),
        ('RATTRAPAGE', 'À rattraper'),
    ]

    etudiant         = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='notes_ue')
    ue               = models.ForeignKey(UniteEnseignement, on_delete=models.CASCADE)
    note             = models.FloatField(
        null=True, blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(20)],
    )
    statut           = models.CharField(max_length=20, choices=STATUT_CHOICES, default='ECHOUE')
    annee_academique = models.CharField(max_length=10, blank=True, null=True)

    class Meta:
        unique_together     = ['etudiant', 'ue', 'annee_academique']
        verbose_name        = "Note Étudiant"
        verbose_name_plural = "Notes Étudiants"

    def save(self, *args, **kwargs):
        if self.note is not None:
            self.statut = 'VALIDE' if self.note >= 10 else 'ECHOUE'
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.etudiant.matricule} — {self.ue.code_ue} : {self.note}/20 ({self.statut})"


# ══════════════════════════════════════════════════════════════════════════
# RATTRAPAGES
# ══════════════════════════════════════════════════════════════════════════

class Rattrapage(models.Model):
    STATUT_CHOICES = [
        ('PROGRAMME',            'Programmé'),
        ('EN_ATTENTE_PAIEMENT',  'En attente de paiement'),
        ('PAIEMENT_SOUMIS',      'Paiement soumis'),
        ('AUTORISE',             'Autorisé à se présenter'),
        ('PASSE',                'Passé'),
        ('ANNULE',               'Annulé'),
    ]

    etudiant         = models.ForeignKey(StudentProfile, on_delete=models.CASCADE, related_name='rattrapages')
    ue               = models.ForeignKey(UniteEnseignement, on_delete=models.CASCADE)
    date             = models.DateTimeField()
    salle            = models.CharField(max_length=50, blank=True, null=True)
    statut           = models.CharField(max_length=25, choices=STATUT_CHOICES, default='PROGRAMME')
    frais            = models.IntegerField(default=0, verbose_name="Frais de rattrapage (FCFA)")
    preuve_paiement  = models.ImageField(upload_to='rattrapages/paiements/', null=True, blank=True)
    valide_par_recouvrement = models.BooleanField(default=False)
    facture_envoyee  = models.BooleanField(default=False, verbose_name="Facture envoyée à l'étudiant")
    note_obtenue     = models.FloatField(null=True, blank=True)
    cree_par         = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL, null=True,
        related_name='rattrapages_crees',
        limit_choices_to={'role': 'CHEF_SERVICE_EXAM'},
    )
    date_creation    = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering            = ['-date_creation']
        verbose_name        = "Rattrapage"
        verbose_name_plural = "Rattrapages"

    def __str__(self):
        return f"Rattrapage {self.ue.code_ue} — {self.etudiant.matricule} ({self.statut})"


# ══════════════════════════════════════════════════════════════════════════
# SUIVI MÉMOIRE — ÉTAPES PAR CHAPITRE
# ══════════════════════════════════════════════════════════════════════════

ETAPES_MEMOIRE_DEFAUT = [
    (1, "Éléments préliminaires",
     "Dédicace, Remerciements, Avant-propos, Résumé, Sommaire, Liste des tableaux et figures"),
    (2, "Introduction générale",
     "Introduction présentant le contexte, la problématique et la structure du mémoire"),
    (3, "Chapitre 1 — Présentation des cadres",
     "Cadre de formation (IIT) et cadre de stage"),
    (4, "Chapitre 2 — Étude préalable du projet",
     "Présentation du projet, problématique, étude de l'existant, solutions, planning prévisionnel"),
    (5, "Chapitre 3 — Analyse et conception",
     "Méthode d'analyse, diagrammes UML (contexte, package, UC, activités, séquences, classes, "
     "objets, état-transition), modèle entité-relationnel"),
    (6, "Chapitre 4 — Réalisation",
     "Matériels et logiciels utilisés, architecture, sécurité, scripts BD, captures d'interfaces "
     "et codes sources"),
    (7, "Chapitre 5 — Guides de déploiement et d'exploitation",
     "Configurations matérielles et logicielles, guide de déploiement, guide d'exploitation"),
    (8, "Chapitre 6 — Guide d'utilisation",
     "Manuel utilisateur complet de l'application"),
    (9, "Conclusion générale et bibliographie",
     "Conclusion générale récapitulative et bibliographie/webographie"),
]


class SuiviMemoireEtape(models.Model):
    STATUT_CHOICES = [
        ('VERROUILLE',   'Verrouillé'),
        ('EN_COURS',     'En cours de rédaction'),
        ('SOUMIS',       'Soumis au directeur'),
        ('EN_REVISION',  'En révision — corrections demandées'),
        ('VALIDE',       'Validé par le directeur'),
    ]

    affectation     = models.ForeignKey(
        AffectationDirecteur, on_delete=models.CASCADE, related_name='suivi_etapes'
    )
    ordre           = models.IntegerField(verbose_name="Numéro d'ordre")
    titre           = models.CharField(max_length=200)
    description     = models.TextField(blank=True)
    statut          = models.CharField(
        max_length=15, choices=STATUT_CHOICES, default='VERROUILLE'
    )
    remarques       = models.TextField(blank=True, default='',
                                       verbose_name="Remarques du directeur")
    fichier             = models.FileField(upload_to='suivi_etapes/', null=True, blank=True)
    fichier_nom         = models.CharField(max_length=255, blank=True, default='')
    fichier_correction  = models.FileField(upload_to='suivi_corrections/', null=True, blank=True,
                                           verbose_name="Document corrigé par le directeur")
    fichier_correction_nom = models.CharField(max_length=255, blank=True, default='')
    date_soumission = models.DateTimeField(null=True, blank=True)
    date_validation = models.DateTimeField(null=True, blank=True)
    valide_par      = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name='etapes_validees',
    )

    class Meta:
        ordering        = ['ordre']
        unique_together = [('affectation', 'ordre')]
        verbose_name        = "Étape suivi mémoire"
        verbose_name_plural = "Étapes suivi mémoire"

    def __str__(self):
        return f"[{self.ordre}] {self.titre} — {self.statut}"


def creer_etapes_suivi(affectation):
    """Crée les 9 étapes par défaut pour une affectation. Étape 1 = EN_COURS, reste VERROUILLE."""
    for ordre, titre, description in ETAPES_MEMOIRE_DEFAUT:
        SuiviMemoireEtape.objects.get_or_create(
            affectation=affectation,
            ordre=ordre,
            defaults={
                'titre':       titre,
                'description': description,
                'statut':      'EN_COURS' if ordre == 1 else 'VERROUILLE',
            },
        )


# ══════════════════════════════════════════════════════════════════════════
# MESSAGERIE DIRECTEUR ↔ ÉTUDIANT
# ══════════════════════════════════════════════════════════════════════════

class Message(models.Model):
    affectation = models.ForeignKey(
        AffectationDirecteur, on_delete=models.CASCADE, related_name='messages'
    )
    expediteur = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='messages_envoyes'
    )
    contenu    = models.TextField()
    date_envoi = models.DateTimeField(auto_now_add=True)
    lu         = models.BooleanField(default=False)

    class Meta:
        ordering            = ['date_envoi']
        verbose_name        = "Message"
        verbose_name_plural = "Messages"

    def __str__(self):
        return f"{self.expediteur.username} → affectation #{self.affectation_id} ({self.date_envoi:%d/%m %H:%M})"


# ══════════════════════════════════════════════════════════════════════════
# RENDEZ-VOUS
# ══════════════════════════════════════════════════════════════════════════

class RendezVous(models.Model):
    STATUT_CHOICES = [
        ('PROPOSE',  'Proposé'),
        ('CONFIRME', 'Confirmé'),
        ('ANNULE',   'Annulé'),
        ('PASSE',    'Passé'),
    ]
    PROPOSE_PAR_CHOICES = [
        ('ETUDIANT',  'Étudiant'),
        ('DIRECTEUR', 'Directeur'),
    ]

    affectation  = models.ForeignKey(
        AffectationDirecteur, on_delete=models.CASCADE, related_name='rendez_vous'
    )
    date_heure   = models.DateTimeField()
    lieu         = models.CharField(max_length=200, blank=True)
    description  = models.TextField(blank=True)
    statut       = models.CharField(max_length=20, choices=STATUT_CHOICES, default='PROPOSE')
    propose_par  = models.CharField(max_length=20, choices=PROPOSE_PAR_CHOICES)
    rappel_1h_envoye    = models.BooleanField(default=False)
    rappel_30min_envoye = models.BooleanField(default=False)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering            = ['date_heure']
        verbose_name        = "Rendez-vous"
        verbose_name_plural = "Rendez-vous"

    def __str__(self):
        return f"RDV {self.date_heure:%d/%m/%Y %H:%M} — {self.affectation} [{self.statut}]"
