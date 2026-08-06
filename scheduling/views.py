from rest_framework import viewsets, permissions, status, serializers
from rest_framework.response import Response
from rest_framework.decorators import action
from django.db.models import Count, Avg
from django.db import models as django_models
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from django.http import FileResponse, Http404
from datetime import timedelta
import os
from rest_framework.views import APIView
from accounts.permissions import IsDirectionAcademique, IsDirectionOrOrganisation
from .models import Soutenance, Indisponibilite, Salle, Evaluation, EvenementCalendrier
from .serializers import (
    SoutenanceSerializer, SalleSerializer, IndisponibiliteSerializer,
    EvaluationSerializer, EvenementCalendrierSerializer,
)
from .permissions import PeutValiderEvaluation
from accounts.permissions import IsDirectionOrOrganisation, IsDirectionAcademique


from documents.models import LogEntry
from .utils import generer_proces_verbal, planification_automatique


# =========================
# SOUTENANCE
# =========================
class SoutenanceViewSet(viewsets.ModelViewSet):
    serializer_class = SoutenanceSerializer
    queryset = Soutenance.objects.all()

    def get_permissions(self):
        if self.action in ['create', 'update', 'partial_update', 'destroy']:
            permission_classes = [IsDirectionOrOrganisation]
        else:
            permission_classes = [permissions.IsAuthenticated]
        return [permission() for permission in permission_classes]

    def get_queryset(self):
        user = self.request.user
        if user.role == 'STUDENT':
            return Soutenance.objects.filter(etudiant__user=user)
        if user.role in ['PRESIDENT_JURY', 'EXAMINER', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER']:
            from django.db.models import Q
            return Soutenance.objects.filter(
                Q(president=user) | Q(examinateur=user) | Q(directeur_memoire=user)
            )
        if user.role in ['ADMIN_ACADEMIC', 'SYSADMIN', 'CHARGE_ORGANISATION', 'CHEF_SERVICE_EXAM']:
            return Soutenance.objects.all()
        return Soutenance.objects.none()

    def perform_create(self, serializer):
        student = serializer.validated_data['etudiant']

        # Vérification conformité dossier complète
        erreurs = student.verifier_conformite_dossier()
        if erreurs:
            raise serializers.ValidationError({"blocage": erreurs})

        # Règle 2 docteurs pour les Masters (vérification au niveau vue)
        filiere = student.filiere_effective
        if filiere and filiere.niveau == 'MASTER':
            president   = serializer.validated_data.get('president')
            examinateur = serializer.validated_data.get('examinateur')
            docteurs = sum(
                1 for m in [president, examinateur]
                if m and getattr(m, 'is_doctor', False)
            )
            if docteurs < 2:
                raise serializers.ValidationError({
                    "jury": (
                        "2 docteurs minimum sont requis dans le jury pour une soutenance de Master "
                        f"(actuellement {docteurs}/2)."
                    )
                })

        soutenance = serializer.save()
        self._notifier_parties(soutenance)

    def _notifier_parties(self, soutenance):
        from accounts.models import Notification
        etudiant_nom = soutenance.etudiant.user.get_full_name()
        date_str  = soutenance.date_soutenance.strftime('%d/%m/%Y à %H:%M')
        salle_str = str(soutenance.salle) if soutenance.salle else 'à définir'

        jury = [
            (soutenance.president,         'Président du jury',     '/jury/notation'),
            (soutenance.examinateur,       'Examinateur',           '/jury/notation'),
            (soutenance.directeur_memoire, 'Directeur de mémoire',  '/directeur/suivi'),
        ]
        for membre, role, lien in jury:
            if membre:
                Notification.objects.create(
                    destinataire=membre,
                    titre=f'[Soutenance] {etudiant_nom} — {date_str}',
                    message=(
                        f"Vous êtes {role} pour la soutenance de {etudiant_nom}.\n\n"
                        f"Date : {date_str}\nSalle : {salle_str}\n\n"
                        f"Veuillez vous assurer d'être disponible."
                    ),
                    type_notif='INFO',
                    lien=lien,
                )

        # Notifier l'étudiant
        Notification.objects.create(
            destinataire=soutenance.etudiant.user,
            titre=f'🎓 Soutenance planifiée — {date_str}',
            message=(
                f"Votre soutenance a été planifiée !\n\n"
                f"Date : {date_str}\nSalle : {salle_str}\n"
                f"Président du jury : {soutenance.president.get_full_name() if soutenance.president else '—'}\n"
                f"Examinateur : {soutenance.examinateur.get_full_name() if soutenance.examinateur else '—'}\n"
                f"Directeur : {soutenance.directeur_memoire.get_full_name() if soutenance.directeur_memoire else '—'}"
            ),
            type_notif='INFO',
            lien='/etudiant',
        )

    @action(detail=False, methods=['get'])
    def salles_disponibles(self, request):
        date_voulue = request.query_params.get('date')
        debut = request.query_params.get('debut')
        fin = request.query_params.get('fin')

        if debut and fin:
            debut_dt = parse_datetime(debut)
            fin_dt = parse_datetime(fin)

            if not debut_dt or not fin_dt:
                raise serializers.ValidationError({
                    "creneau": "Les parametres 'debut' et 'fin' doivent etre des datetime ISO valides."
                })

            if debut_dt > fin_dt:
                raise serializers.ValidationError({
                    "creneau": "Le parametre 'debut' doit etre inferieur ou egal a 'fin'."
                })

            salles_occupees = Soutenance.objects.filter(
                date_soutenance__range=(debut_dt, fin_dt)
            ).values_list('salle_id', flat=True)
        else:
            date_voulue_dt = parse_datetime(date_voulue) if date_voulue else None

            if not date_voulue_dt:
                raise serializers.ValidationError({
                    "date": "Le parametre 'date' doit etre un datetime ISO valide, ou utilisez 'debut' et 'fin'."
                })

            start_time = date_voulue_dt - timedelta(minutes=59)
            end_time = date_voulue_dt + timedelta(minutes=59)

            salles_occupees = Soutenance.objects.filter(
                date_soutenance__range=(start_time, end_time)
            ).values_list('salle_id', flat=True)

        disponibles = Salle.objects.exclude(id__in=salles_occupees)

        serializer = SalleSerializer(disponibles, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'], permission_classes=[IsDirectionOrOrganisation])
    def etudiants_sans_soutenance(self, request):
        """Étudiants avec thème VALIDATED mais sans Soutenance encore planifiée."""
        from academic.models import StudentProfile, ThemeSoutenance
        deja_planifies = Soutenance.objects.values_list('etudiant_id', flat=True)
        themes = (
            ThemeSoutenance.objects
            .filter(statut='VALIDATED')
            .exclude(etudiant_id__in=deja_planifies)
            .select_related('etudiant__user', 'etudiant__filiere')
        )
        result = []
        for theme in themes:
            etudiant = theme.etudiant
            result.append({
                'etudiant_id':  etudiant.id,
                'theme_id':     theme.id,
                'nom':          etudiant.user.last_name,
                'prenom':       etudiant.user.first_name,
                'matricule':    etudiant.matricule,
                'filiere':      etudiant.get_filiere_choisie_display() if etudiant.filiere_choisie else (etudiant.filiere.code if etudiant.filiere else '—'),
                'titre_theme':  theme.titre,
                'est_eligible': etudiant.is_eligible,
            })
        return Response(result)

    @action(detail=True, methods=['patch'], permission_classes=[IsDirectionAcademique])
    def cloturer(self, request, pk=None):
        """Clôture une soutenance après que le jury a signé l'évaluation."""
        soutenance = self.get_object()
        if soutenance.est_cloturee:
            return Response({'detail': 'Soutenance déjà clôturée.'}, status=400)
        try:
            if not soutenance.resultat.est_signe_par_tous:
                return Response({'detail': "L'évaluation doit être signée par le président avant clôture."}, status=400)
        except Evaluation.DoesNotExist:
            return Response({'detail': 'Aucune évaluation enregistrée pour cette soutenance.'}, status=400)
        Soutenance.objects.filter(pk=soutenance.pk).update(est_cloturee=True)
        soutenance.refresh_from_db()
        return Response(SoutenanceSerializer(soutenance).data)

    @action(detail=False, methods=['post'], url_path='planification-auto',
            permission_classes=[IsDirectionOrOrganisation])
    def planification_auto(self, request):
        """
        Lance l'algorithme de planification automatique des soutenances.

        Body JSON attendu :
        {
            "creneaux"        : ["2025-07-10T08:00:00", ...],
            "session"         : "7",
            "salles_ids"      : [1, 2],       // optionnel
            "presidents_ids"  : [10, 11],     // optionnel
            "examinateurs_ids": [20, 21]      // optionnel
        }
        """
        from django.utils.dateparse import parse_datetime
        from accounts.models import User
        from .models import Salle

        # ── Créneaux ─────────────────────────────────────────────────────
        creneaux_raw = request.data.get('creneaux', [])
        if not creneaux_raw:
            return Response(
                {'detail': 'Le champ "creneaux" est requis (liste de dates ISO).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        creneaux = []
        for c in creneaux_raw:
            dt = parse_datetime(c)
            if not dt:
                return Response(
                    {'detail': f'Créneau invalide : {c}. Format attendu : YYYY-MM-DDTHH:MM:SS'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            creneaux.append(dt)

        # ── Session ───────────────────────────────────────────────────────
        session = str(request.data.get('session', ''))
        if not session:
            return Response(
                {'detail': 'Le champ "session" est requis (ex: "7" pour juillet).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # ── Ressources optionnelles ───────────────────────────────────────
        salles_ids = request.data.get('salles_ids')
        salles = Salle.objects.filter(
            id__in=salles_ids, est_disponible=True
        ) if salles_ids else None

        presidents_ids = request.data.get('presidents_ids')
        presidents = User.objects.filter(
            id__in=presidents_ids, role='PRESIDENT_JURY', is_active=True
        ) if presidents_ids else None

        examinateurs_ids = request.data.get('examinateurs_ids')
        examinateurs = User.objects.filter(
            id__in=examinateurs_ids, role='EXAMINER', is_active=True
        ) if examinateurs_ids else None

        # ── Lancement ─────────────────────────────────────────────────────
        try:
            resultat = planification_automatique(
                creneaux=creneaux,
                session=session,
                salles=salles,
                presidents=presidents,
                examinateurs=examinateurs,
            )
        except Exception as exc:
            return Response(
                {'detail': f'Erreur lors de la planification : {str(exc)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        http_status = (
            status.HTTP_200_OK if resultat.get('taux', 0) > 0
            else status.HTTP_207_MULTI_STATUS
        )
        return Response(resultat, status=http_status)

    @action(detail=False, methods=['get'], permission_classes=[IsDirectionAcademique])
    def statistiques_session(self, request):
        stats = {
            "total_soutenances": Soutenance.objects.count(),
            "soutenances_cloturees": Soutenance.objects.filter(est_cloturee=True).count(),
            "moyenne_generale": Evaluation.objects.aggregate(Avg('note_maitrise'))['note_maitrise__avg'],
            "repartition_mentions": list(
                Evaluation.objects.values('mention').annotate(nombre=Count('mention'))
            )
        }
        return Response(stats)




# =========================
# SALLE
# =========================
class SalleViewSet(viewsets.ModelViewSet):
    queryset = Salle.objects.all()
    serializer_class = SalleSerializer


# =========================
# INDISPONIBILITE
# =========================
class IndisponibiliteViewSet(viewsets.ModelViewSet):
    queryset = Indisponibilite.objects.all()
    serializer_class = IndisponibiliteSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        role = getattr(user, 'role', None)

        if role == 'STUDENT':
            return Indisponibilite.objects.none()

        if role in ['EXAMINER', 'PRESIDENT_JURY', 'DIRECTOR']:
            return Indisponibilite.objects.filter(
                django_models.Q(utilisateur=user) | django_models.Q(salle__isnull=False)
            )

        return super().get_queryset()

    def perform_create(self, serializer):
        if self.request.user.role == 'EXAMINER':
            serializer.save(utilisateur=self.request.user)
        else:
            serializer.save()


# =========================
# EVALUATION
# =========================
class EvaluationViewSet(viewsets.ModelViewSet):
    queryset = Evaluation.objects.all()
    serializer_class = EvaluationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        if user.role in ['PRESIDENT_JURY', 'EXAMINER', 'INTERNAL_TRAINER', 'EXTERNAL_TRAINER']:
            return Evaluation.objects.filter(
                django_models.Q(soutenance__president=user) |
                django_models.Q(soutenance__examinateur=user) |
                django_models.Q(soutenance__directeur_memoire=user)
            )
        if user.role in ['ADMIN_ACADEMIC', 'SYSADMIN', 'CHARGE_ORGANISATION', 'CHEF_SERVICE_EXAM']:
            return Evaluation.objects.all()
        return Evaluation.objects.none()

    def get_permissions(self):
        # get_queryset filtre déjà qui voit quoi ; pas besoin de EstMembreJury en plus
        if self.action == 'valider':
            return [permissions.IsAuthenticated(), PeutValiderEvaluation()]
        return [permissions.IsAuthenticated()]

    def perform_update(self, serializer):
        evaluation = serializer.save()

        LogEntry.objects.create(
            utilisateur=self.request.user,
            action='UPDATE',
            objet_type='Evaluation',
            objet_id=evaluation.id,
            details={
                'note_presentation': evaluation.note_presentation,
                'note_maitrise':     evaluation.note_maitrise,
                'note_memoire':      evaluation.note_memoire,
                'note_reponses':     evaluation.note_reponses,
                'note_finale':       evaluation.note_finale,
                'mention':           evaluation.mention,
            }
        )

    @action(detail=True, methods=['post'], url_path='valider')
    def valider(self, request, pk=None):
        evaluation = self.get_object()

        if evaluation.est_signe_par_tous:
            return Response({'detail': 'Déjà validée'}, status=400)

        champs = ['note_presentation', 'note_maitrise', 'note_memoire', 'note_reponses']
        if any(getattr(evaluation, c) is None for c in champs):
            return Response({'detail': 'Notes incomplètes'}, status=400)

        evaluation.est_signe_par_tous = True
        evaluation.save()

        generer_proces_verbal(evaluation)

        LogEntry.objects.create(
            utilisateur=request.user,
            action='VALIDATE',
            objet_type='Evaluation',
            objet_id=evaluation.id,
            details={'validation': 'PV généré'}
        )

        pv_url = None
        if evaluation.pv_genere:
            try:
                pv_url = request.build_absolute_uri(evaluation.pv_genere.url)
            except Exception:
                pass

        return Response({
            'message': 'PV généré et signé avec succès.',
            'pv_url':  pv_url,
            'evaluation_id': evaluation.id,
        }, status=200)

    @action(detail=True, methods=['get'], url_path='telecharger-pv')
    def telecharger_pv(self, request, pk=None):
        evaluation = self.get_object()

        if not evaluation.pv_genere:
            generer_proces_verbal(evaluation)

        if not evaluation.pv_genere or not os.path.exists(evaluation.pv_genere.path):
            raise Http404()

        return FileResponse(
            open(evaluation.pv_genere.path, 'rb'),
            as_attachment=True,
            filename=os.path.basename(evaluation.pv_genere.name)
        )


# ══════════════════════════════════════════════════════════════════════════
# CALENDRIER DYNAMIQUE
# ══════════════════════════════════════════════════════════════════════════

_CALENDRIER_WRITE_ROLES = ('ADMIN_ACADEMIC', 'SYSADMIN', 'CHARGE_ORGANISATION', 'CHEF_SERVICE_EXAM')


class EvenementCalendrierListCreateView(APIView):
    """GET /api/scheduling/evenements/  |  POST (rôles admin/organisation)"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        qs = EvenementCalendrier.objects.select_related('cree_par').all()
        type_filter = request.query_params.get('type')
        if type_filter:
            qs = qs.filter(type_evenement=type_filter)
        return Response(EvenementCalendrierSerializer(qs, many=True).data)

    def post(self, request):
        if request.user.role not in _CALENDRIER_WRITE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)
        serializer = EvenementCalendrierSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        evt = serializer.save(cree_par=request.user)
        return Response(EvenementCalendrierSerializer(evt).data, status=201)


class EvenementCalendrierDetailView(APIView):
    """GET / PATCH / DELETE /api/scheduling/evenements/<pk>/"""
    permission_classes = [permissions.IsAuthenticated]

    def _get(self, pk):
        try:
            return EvenementCalendrier.objects.get(pk=pk)
        except EvenementCalendrier.DoesNotExist:
            return None

    def get(self, request, pk):
        evt = self._get(pk)
        if not evt:
            return Response({'detail': 'Introuvable.'}, status=404)
        return Response(EvenementCalendrierSerializer(evt).data)

    def patch(self, request, pk):
        if request.user.role not in _CALENDRIER_WRITE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)
        evt = self._get(pk)
        if not evt:
            return Response({'detail': 'Introuvable.'}, status=404)
        serializer = EvenementCalendrierSerializer(evt, data=request.data, partial=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, pk):
        if request.user.role not in _CALENDRIER_WRITE_ROLES:
            return Response({'detail': 'Non autorisé.'}, status=403)
        evt = self._get(pk)
        if not evt:
            return Response({'detail': 'Introuvable.'}, status=404)
        evt.delete()
        return Response(status=204)
