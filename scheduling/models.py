from datetime import timedelta

from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from academic.models import StudentProfile, ThemeSoutenance  # import ajouté



class Salle(models.Model):
    nom = models.CharField(max_length=50, verbose_name="Nom de la salle")
    capacite = models.IntegerField(default=30)
    equipements = models.TextField(help_text="Videoprojecteur, Sonorisation, etc.")
    est_disponible = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nom} ({self.capacite} places)"


class Soutenance(models.Model):
    SESSION_CHOICES = [(str(i), f"Session {i}") for i in range(1, 13)]

    etudiant = models.OneToOneField(StudentProfile, on_delete=models.CASCADE, related_name="soutenance")
    theme = models.ForeignKey(ThemeSoutenance, on_delete=models.PROTECT)
    salle = models.ForeignKey(Salle, on_delete=models.SET_NULL, null=True)
    date_soutenance = models.DateTimeField(verbose_name="Date et Heure")
    session = models.CharField(max_length=2, choices=SESSION_CHOICES, verbose_name="Session Mensuelle")

    president = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="presidences",
        limit_choices_to={'role__in': ['PRESIDENT_JURY', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER', 'EXAMINER']}
    )
    examinateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="examinations",
        limit_choices_to={'role__in': ['EXAMINER', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER']}
    )
    directeur_memoire = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="directions",
        limit_choices_to={'role__in': ['INTERNAL_TRAINER', 'EXTERNAL_TRAINER']}
    )

    pre_soutenance_validee = models.BooleanField(default=False)
    est_cloturee = models.BooleanField(default=False)
    lien_meet = models.URLField(blank=True, null=True)

    class Meta:
        verbose_name = "Soutenance"
        constraints = [
            models.UniqueConstraint(fields=['salle', 'date_soutenance'], name='unique_salle_par_date')
        ]

    def clean(self):
        """Règles métier IPNET — appelé par full_clean() avant chaque save.
        L'éligibilité stricte (UE, paiement, plagiat) est vérifiée dans
        SoutenanceViewSet.perform_create pour laisser l'admin créer via Django admin.
        """

        # Conflit de salle — timedelta(hours=1) pour couvrir exactement la durée
        if self.salle and self.date_soutenance:
            debut_fenetre = self.date_soutenance - timedelta(hours=1)
            fin_fenetre   = self.date_soutenance + timedelta(hours=1)
            conflit = Soutenance.objects.filter(
                salle=self.salle,
                date_soutenance__range=(debut_fenetre, fin_fenetre)
            ).exclude(id=self.id)
            if conflit.exists():
                raise ValidationError(
                    f"La salle {self.salle.nom} est déjà occupée sur ce créneau. "
                    f"Les soutenances durent 1 heure."
                )

        # Règle 2 docteurs pour les Masters
        filiere = self.etudiant.filiere_effective
        if filiere and filiere.niveau == 'MASTER':
            if not getattr(self.president, 'is_doctor', False):
                raise ValidationError(
                    "Le Président du jury doit être Docteur pour une soutenance de Master."
                )
            if not getattr(self.examinateur, 'is_doctor', False):
                raise ValidationError(
                    "L'Examinateur doit être Docteur pour une soutenance de Master."
                )

        # Indisponibilités membres du jury
        for membre in [self.president, self.examinateur, self.directeur_memoire]:
            if membre and Indisponibilite.objects.filter(
                utilisateur=membre,
                date_debut__lt=self.date_soutenance,
                date_fin__gt=self.date_soutenance,
            ).exists():
                raise ValidationError(
                    f"{membre.get_full_name()} est indisponible à cette date."
                )

        # Indisponibilité salle
        if self.salle and Indisponibilite.objects.filter(
            salle=self.salle,
            date_debut__lt=self.date_soutenance,
            date_fin__gt=self.date_soutenance,
        ).exists():
            raise ValidationError(f"La salle {self.salle.nom} est indisponible.")

    def save(self, *args, **kwargs):
        if self.pk:
            original = Soutenance.objects.get(pk=self.pk)
            if original.est_cloturee:
                raise ValidationError("Soutenance clôturée — modifications interdites.")
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Soutenance de {self.etudiant.user.last_name} - {self.date_soutenance}"


class Evaluation(models.Model):
    soutenance = models.OneToOneField(Soutenance, on_delete=models.CASCADE, related_name="resultat")

    note_presentation = models.FloatField(default=0)
    note_maitrise = models.FloatField(default=0)
    note_memoire = models.FloatField(default=0)
    note_reponses = models.FloatField(default=0)
    remarques_jury = models.TextField(blank=True)
    mention = models.CharField(max_length=50, blank=True)
    pv_genere = models.FileField(upload_to='pvs/', blank=True, null=True)
    est_signe_par_tous = models.BooleanField(default=False)

    @property
    def note_finale(self):
        return (self.note_presentation + self.note_maitrise + self.note_memoire + self.note_reponses) / 4
    
    def save(self, *args, **kwargs):
        # Calcul de la note finale à partir des quatre notes
        note = (self.note_presentation + self.note_maitrise + self.note_memoire + self.note_reponses) / 4
        if note >= 16:
            self.mention = "Très bien"
        elif note >= 14:
            self.mention = "Bien"
        elif note >= 12:
            self.mention = "Assez bien"
        elif note >= 10:
            self.mention = "Passable"
        else:
            self.mention = "Non admis"
        super().save(*args, **kwargs)


class Indisponibilite(models.Model):
    TYPE_CHOICES = [
        ('JURY', 'Membre du jury'),
        ('SALLE', 'Salle'),
    ]

    type_indisponible = models.CharField(max_length=10, choices=TYPE_CHOICES)
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='indisponibilites',
        limit_choices_to={'role__in': ['EXAMINER', 'PRESIDENT_JURY', 'DIRECTOR']}
    )
    salle = models.ForeignKey(
        Salle,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='indisponibilites'
    )
    date_debut = models.DateTimeField()
    date_fin = models.DateTimeField()
    raison = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        ordering = ['date_debut']

    def clean(self):
        if not self.utilisateur and not self.salle:
            raise ValidationError("L'indisponibilité doit concerner un utilisateur ou une salle.")
        if self.utilisateur and self.salle:
            raise ValidationError("L'indisponibilité ne peut concerner à la fois un utilisateur et une salle.")
        if self.date_debut >= self.date_fin:
            raise ValidationError("La date de début doit être antérieure à la date de fin.")

    def __str__(self):
        if self.utilisateur:
            return f"{self.utilisateur.get_full_name()} indisponible du {self.date_debut} au {self.date_fin}"
        return f"Salle {self.salle.nom} indisponible du {self.date_debut} au {self.date_fin}"


# ══════════════════════════════════════════════════════════════════════════
# CALENDRIER DYNAMIQUE
# ══════════════════════════════════════════════════════════════════════════

class EvenementCalendrier(models.Model):
    TYPE_CHOICES = [
        ('DEPOT_MEMOIRE',      'Dépôt mémoire'),
        ('LIMITE_CORRECTIONS', 'Limite corrections'),
        ('SOUTENANCE',         'Soutenance'),
        ('RATTRAPAGE',         'Rattrapage'),
        ('REUNION',            'Réunion'),
        ('AUTRE',              'Autre'),
    ]

    titre           = models.CharField(max_length=255)
    type_evenement  = models.CharField(max_length=25, choices=TYPE_CHOICES, default='AUTRE')
    description     = models.TextField(blank=True, null=True)
    date_debut      = models.DateTimeField()
    date_fin        = models.DateTimeField(null=True, blank=True)
    tout_la_journee = models.BooleanField(default=False)
    couleur         = models.CharField(max_length=7, default='#C8963E')
    soutenance      = models.ForeignKey(
        Soutenance, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='evenements',
    )
    cree_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL, null=True,
        related_name='evenements_crees',
    )
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering            = ['date_debut']
        verbose_name        = "Événement Calendrier"
        verbose_name_plural = "Événements Calendrier"

    def __str__(self):
        return f"[{self.type_evenement}] {self.titre} — {self.date_debut:%d/%m/%Y}"
