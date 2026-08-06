from django.db import models
from django.contrib.auth.models import AbstractUser
from django.conf import settings

class User(AbstractUser):
    # Liste des 10 rôles définis dans ton planning et cahier des charges
    ROLE_CHOICES = [
        ('SYSADMIN', 'Administrateur Système'),
        ('ADMIN_ACADEMIC', 'Direction Académique'),
        ('CHEF_SERVICE_EXAM', 'Chef Service Examen'),
        ('SERVICE_RECOUVREMENT', 'Service de Recouvrement'),
        ('CHARGE_ORGANISATION', 'Chargé d\'Organisation'),
        ('STUDENT', 'Étudiant'),
        ('INTERNAL_TRAINER', 'Formateur Interne'),
        ('EXTERNAL_TRAINER', 'Formateur Externe'),
        ('EXAMINER', 'Examinateur'),
        ('PRESIDENT_JURY', 'Président du Jury'),
        ('MC', 'Maître de Cérémonie'),
    ]

    NIVEAU_PRO_CHOICES = [
        ('LICENCE',      'Licencié(e)'),
        ('MASTER',       'Master'),
        ('DOCTORAT',     'Docteur(e)'),
        ('PROFESSORAT',  'Professeur(e)'),
    ]

    role = models.CharField(
        max_length=30,
        choices=ROLE_CHOICES,
        default='STUDENT',
        verbose_name="Rôle utilisateur"
    )

    niveau_professionnel = models.CharField(
        max_length=20, choices=NIVEAU_PRO_CHOICES,
        blank=True, null=True,
        verbose_name="Niveau professionnel",
        help_text="Obligatoire pour les directeurs de mémoire et examinateurs"
    )

    # Informations de contact professionnelles
    phone_number = models.CharField(max_length=20, blank=True, null=True, verbose_name="Numéro de téléphone")
    
    # Pour les règles Master (Règle 5 : 2 docteurs minimum)
    is_doctor = models.BooleanField(
        default=False, 
        verbose_name="Est Docteur ?",
        help_text="Obligatoire pour être Président ou Examinateur en Master"
    )

    # Pour la Règle 3 : Priorité aux formateurs internes
    is_internal = models.BooleanField(
        default=True,
        verbose_name="Personnel Interne IPNET"
    )

    FILIERE_CHOICES = [
        ('GL',   'Génie Logiciel'),
        ('CS',   'Cybersécurité'),
        ('RSS',  'Réseaux Systèmes Sécurité'),
        ('DWM',  'Développement Web & Mobile'),
        ('WDIG', 'Web Design Infographie Multimédia'),
    ]

    filiere_principale = models.CharField(
        max_length=10, choices=FILIERE_CHOICES,
        blank=True, null=True,
        verbose_name="Filière d'enseignement",
        help_text="Filière dans laquelle intervient l'enseignant",
    )

    matricule = models.CharField(
        max_length=30, blank=True, null=True, unique=True,
        verbose_name="Matricule",
        help_text="SA-xxx (administrateur système), DM-xxx (directeur), EX-xxx (examinateur), DA-xxx (direction), SE-xxx (examen), SR-xxx (recouvrement), CO-xxx (organisation)",
    )

    GENRE_CHOICES = [('M', 'Masculin'), ('F', 'Féminin')]
    genre = models.CharField(
        max_length=1, choices=GENRE_CHOICES, blank=True, default='',
        verbose_name="Genre"
    )

    class Meta:
        verbose_name = "Utilisateur"
        verbose_name_plural = "Utilisateurs"

    def get_charge_travail(self):
        if self.role in ['INTERNAL_TRAINER', 'EXTERNAL_TRAINER']:
            return self.directions.count()
        return 0

    def __str__(self):
        return f"{self.get_full_name()} ({self.get_role_display()})"


class Notification(models.Model):
    TYPE_CHOICES = [
        ('INFO',        'Information'),
        ('AFFECTATION', 'Affectation directeur'),
        ('ANNOTATION',  'Annotation mémoire'),
        ('RATTRAPAGE',  'Rattrapage'),
        ('PAIEMENT',    'Paiement'),
        ('SOUTENANCE',  'Soutenance'),
        ('THEME',       'Thème mémoire'),
        ('MESSAGE',     'Message direct'),
        ('RENDEZ_VOUS', 'Rendez-vous'),
    ]

    destinataire = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    titre       = models.CharField(max_length=255)
    message     = models.TextField()
    type_notif  = models.CharField(max_length=20, choices=TYPE_CHOICES, default='INFO')
    lu          = models.BooleanField(default=False)
    lien        = models.CharField(max_length=255, blank=True, null=True)
    date_creation = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date_creation']
        verbose_name        = "Notification"
        verbose_name_plural = "Notifications"

    def __str__(self):
        return f"[{self.type_notif}] {self.titre} → {self.destinataire.username}"
