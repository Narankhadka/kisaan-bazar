import os
import re

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from rest_framework import serializers
from rest_framework.reverse import reverse

from apps.crops.models import Crop
from .models import User

# All 77 Nepal districts (must match the frontend list)
VALID_DISTRICTS = {
    # कोशी प्रदेश
    'ताप्लेजुङ', 'पाँचथर', 'इलाम', 'झापा', 'मोरङ', 'सुनसरी',
    'धनकुटा', 'तेह्रथुम', 'संखुवासभा', 'भोजपुर', 'सोलुखुम्बु',
    'ओखलढुंगा', 'खोटाङ', 'उदयपुर',
    # मधेश प्रदेश
    'सप्तरी', 'सिरहा', 'धनुषा', 'महोत्तरी', 'सर्लाही',
    'रौतहट', 'बारा', 'पर्सा',
    # बागमती प्रदेश
    'सिन्धुली', 'रामेछाप', 'दोलखा', 'सिन्धुपाल्चोक', 'काभ्रेपलाञ्चोक',
    'ललितपुर', 'भक्तपुर', 'काठमाडौं', 'नुवाकोट', 'रसुवा',
    'धादिङ', 'मकवानपुर', 'चितवन',
    # गण्डकी प्रदेश
    'गोरखा', 'लमजुङ', 'तनहुँ', 'कास्की', 'मनाङ', 'मुस्ताङ',
    'म्याग्दी', 'पर्वत', 'बाग्लुङ', 'स्याङजा', 'नवलपुर',
    # लुम्बिनी प्रदेश
    'रुपन्देही', 'कपिलवस्तु', 'नवलपरासी', 'पाल्पा', 'गुल्मी',
    'अर्घाखाँची', 'प्युठान', 'रोल्पा', 'रुकुम पूर्व',
    'दाङ', 'बाँके', 'बर्दिया',
    # कर्णाली प्रदेश
    'डोल्पा', 'मुगु', 'हुम्ला', 'जुम्ला', 'कालिकोट',
    'दैलेख', 'जाजरकोट', 'रुकुम पश्चिम', 'सल्यान', 'सुर्खेत',
    # सुदूरपश्चिम प्रदेश
    'कैलाली', 'कञ्चनपुर', 'डडेल्धुरा', 'बैतडी', 'डोटी',
    'अछाम', 'बाजुरा', 'बझाङ', 'दार्चुला',
}

_NEPAL_PHONE_RE = re.compile(r'^(97|98)[0-9]{8}$')
_ALLOWED_PHOTO_EXT = {'.jpg', '.jpeg', '.png', '.webp'}
_ALLOWED_ID_EXT = {'.jpg', '.jpeg', '.png'}
_MAX_PROFILE_BYTES = 2 * 1024 * 1024   # 2 MB
_MAX_ID_BYTES = 5 * 1024 * 1024         # 5 MB


def validate_nepal_phone(value):
    if value and not _NEPAL_PHONE_RE.match(value):
        raise serializers.ValidationError(
            "नेपाली मोबाइल नम्बर मात्र मान्य छ (98XXXXXXXX वा 97XXXXXXXX)।"
        )


def validate_district(value):
    if value and value not in VALID_DISTRICTS:
        raise serializers.ValidationError(
            "नेपालको ७७ जिल्लामध्ये एक छान्नुस्।"
        )


class ProfilePhotoMixin:
    def validate_profile_photo(self, value):
        if value:
            ext = os.path.splitext(value.name)[1].lower()
            if ext not in _ALLOWED_PHOTO_EXT:
                raise serializers.ValidationError("jpg, jpeg, png, webp मात्र मान्य छ।")
            if value.size > _MAX_PROFILE_BYTES:
                raise serializers.ValidationError("प्रोफाइल फोटो २MB भन्दा बढी हुँदैन।")
        return value


class RegisterSerializer(ProfilePhotoMixin, serializers.ModelSerializer):
    role = serializers.ChoiceField(choices=(User.Role.BUYER, User.Role.FARMER), default=User.Role.BUYER)
    phone = serializers.CharField(required=True, allow_blank=False, max_length=10)
    password = serializers.CharField(write_only=True, min_length=8)
    main_crops = serializers.PrimaryKeyRelatedField(
        queryset=Crop.objects.all(), many=True, required=False
    )

    class Meta:
        model = User
        fields = (
            "email", "password", "role",
            "full_name", "phone", "district",
            "municipality", "ward_number", "farm_size_ropani",
            "business_type", "main_crops",
            "profile_photo", "id_type", "id_number",
            "id_front_photo", "id_back_photo",
        )

        extra_kwargs = {
            "id_number": {"write_only": True},
            "id_front_photo": {"write_only": True},
            "id_back_photo": {"write_only": True},
        }

    def validate_phone(self, value):
        validate_nepal_phone(value)
        if User.objects.filter(Q(phone=value) | Q(username=value)).exists():
            raise serializers.ValidationError(
                "यो फोन नम्बर पहिले नै दर्ता भएको छ।"
            )
        return value

    def validate_district(self, value):
        validate_district(value)
        return value

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as e:
            raise serializers.ValidationError(list(e.messages))
        return value

    def _validate_id_photo(self, value):
        if value:
            ext = os.path.splitext(value.name)[1].lower()
            if ext not in _ALLOWED_ID_EXT:
                raise serializers.ValidationError("jpg, jpeg, png मात्र मान्य छ।")
            if value.size > _MAX_ID_BYTES:
                raise serializers.ValidationError("ID फोटो ५MB भन्दा बढी हुँदैन।")
        return value

    def validate_id_front_photo(self, value):
        return self._validate_id_photo(value)

    def validate_id_back_photo(self, value):
        return self._validate_id_photo(value)

    def validate(self, attrs):
        role = attrs.get("role", "BUYER")
        if role == "FARMER":
            if not attrs.get("id_front_photo"):
                raise serializers.ValidationError(
                    {"id_front_photo": "किसानको लागि परिचयपत्रको अगाडिको फोटो अनिवार्य छ।"}
                )
        return attrs

    def create(self, validated_data):
        main_crops = validated_data.pop("main_crops", [])
        password = validated_data.pop("password")
        # Phone number is used as the username for login
        validated_data["username"] = validated_data["phone"]
        user = User(**validated_data)
        user.set_password(password)
        try:
            with transaction.atomic():
                user.save()
                if main_crops:
                    user.main_crops.set(main_crops)
        except IntegrityError:
            # Concurrent registrations share the unique username constraint.
            self.validate_phone(user.phone)
            raise
        return user


class UserSerializer(ProfilePhotoMixin, serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "id", "username", "email", "role",
            "full_name", "phone", "district", "address",
            "municipality", "ward_number", "farm_size_ropani", "business_type",
            "profile_photo", "id_type", "is_id_verified", "is_verified",
            "is_phone_verified",
        )
        read_only_fields = (
            "id", "username", "phone", "role", "id_type", "is_verified",
            "is_id_verified", "is_phone_verified",
        )

    def validate(self, attrs):
        protected = set(self.Meta.read_only_fields) | {
            "is_staff", "is_superuser", "is_active", "groups", "user_permissions",
            "password", "phone_otp", "phone_otp_created_at",
        }
        errors = {}
        for field in protected.intersection(self.initial_data):
            # Existing profile forms submit the current phone with each edit.
            if field == "phone" and self.initial_data[field] == self.instance.phone:
                continue
            errors[field] = "यो विवरण परिवर्तन गर्न मिल्दैन।"
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save(update_fields=[*validated_data, "updated_at"])
        return instance

    def validate_district(self, value):
        validate_district(value)
        return value


class AdminUserSerializer(serializers.ModelSerializer):
    """Only return links to the authenticated document endpoint."""

    id_front_photo = serializers.SerializerMethodField()
    id_back_photo = serializers.SerializerMethodField()

    def _document_url(self, user, side):
        return reverse(
            "admin-document", kwargs={"pk": user.pk, "side": side},
            request=self.context.get("request"),
        )

    def get_id_front_photo(self, user):
        return self._document_url(user, "front") if user.id_front_photo else None

    def get_id_back_photo(self, user):
        return self._document_url(user, "back") if user.id_back_photo else None

    class Meta:
        model = User
        fields = (
            "id", "username", "email", "role",
            "full_name", "phone", "district", "address",
            "municipality", "ward_number", "farm_size_ropani", "business_type",
            "profile_photo",
            "id_type", "id_number", "id_front_photo", "id_back_photo",
            "is_id_verified", "is_verified", "is_phone_verified",
            "date_joined",
        )
        read_only_fields = fields
