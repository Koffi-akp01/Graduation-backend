from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from .models import User

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name', 'email', 'role', 'matricule', 'is_doctor', 'is_internal']
        read_only_fields = ['id', 'role', 'matricule']

class MyTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['role'] = user.role
        return token

    def validate(self, attrs):
        # Allow login with email in the username field
        username_or_email = attrs.get('username', '')
        if '@' in username_or_email:
            try:
                user_obj = User.objects.get(email=username_or_email)
                attrs['username'] = user_obj.username
            except User.DoesNotExist:
                pass

        data = super().validate(attrs)
        data['role']     = self.user.role
        data['username'] = self.user.username
        data['user'] = {
            'id':         self.user.id,
            'username':   self.user.username,
            'email':      self.user.email,
            'role':       self.user.role,
            'first_name': self.user.first_name,
            'last_name':  self.user.last_name,
            'genre':      getattr(self.user, 'genre', ''),
        }
        return data