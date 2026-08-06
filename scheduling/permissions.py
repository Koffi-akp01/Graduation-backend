from rest_framework import permissions

class EstMembreJury(permissions.BasePermission):
    """Autorise les membres du jury liés à la soutenance à modifier les notes."""
    def has_object_permission(self, request, view, obj):
        # obj est une instance de Evaluation
        soutenance = obj.soutenance
        user = request.user
        # Vérifie si l'utilisateur fait partie du jury
        return user in [soutenance.president, soutenance.examinateur, soutenance.directeur_memoire]

class EstPresidentJury(permissions.BasePermission):
    """Autorise uniquement le président à valider l'évaluation."""
    def has_object_permission(self, request, view, obj):
        return obj.soutenance.president == request.user

class PeutValiderEvaluation(permissions.BasePermission):
    """N'importe quel membre du jury (président, examinateur, directeur) OU un
    admin peut valider l'évaluation, à condition que les notes soient saisies."""
    ADMIN_ROLES = {'ADMIN_ACADEMIC', 'SYSADMIN', 'CHARGE_ORGANISATION', 'CHEF_SERVICE_EXAM'}

    def has_object_permission(self, request, view, obj):
        user = request.user
        soutenance = obj.soutenance
        is_jury = user in [soutenance.president, soutenance.examinateur, soutenance.directeur_memoire]
        is_admin = getattr(user, 'role', None) in self.ADMIN_ROLES
        if not (is_jury or is_admin):
            return False
        return all([
            obj.note_presentation is not None,
            obj.note_maitrise is not None,
            obj.note_memoire is not None,
            obj.note_reponses is not None,
        ])