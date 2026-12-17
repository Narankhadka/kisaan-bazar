import os
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.users.models import User
from apps.crops.models import Crop
from apps.listings.models import Listing
from apps.prices.models import DailyPrice


class Command(BaseCommand):
    help = "Create portfolio demo data"

    @transaction.atomic
    def handle(self, *args, **options):
        if not getattr(settings, "DEMO_MODE", False):
            raise CommandError("Demo settings required.")

        if os.getenv("RENDER") != "true":
            raise CommandError("Render environment required.")

        password = os.environ["DEMO_PASSWORD"]

        if len(password) < 12:
            raise CommandError("Use at least 12 characters.")

        def create_account(username, role, name):
            user, created = User.objects.get_or_create(
                username=username,
                role=role,
                is_staff=False,
                is_superuser=False,
                defaults={
                    "full_name": name,
                    "district": "Lalitpur",
                    "is_verified": True,
                    "is_phone_verified": True,
                    "is_id_verified": True,
                },
            )

            if created:
                user.set_password(password)
                user.save(update_fields=["password"])

            return user, created

        farmer, new_farmer = create_account(
            "demo_farmer", "FARMER", "Demo Farmer"
        )

        create_account(
            "demo_buyer", "BUYER", "Demo Buyer"
        )

        crops = [
            ("Potato", 45, 100),
            ("Tomato", 60, 80),
            ("Ginger", 90, 50),
            ("Carrot", 75, 120),
            ("Onion", 55, 200),
            ("Cucumber", 65, 90),
            ("Apple", 250, 60),
            ("Grapes", 350, 40),
        ]

        today = timezone.localdate()

        for name, price, quantity in crops:
            crop = Crop.objects.get(name_english=name)

            if new_farmer:
                Listing.objects.create(
                    farmer=farmer,
                    crop=crop,
                    quantity_kg=quantity,
                    asking_price=price,
                    district="Lalitpur",
                    description=f"Fresh {name} - Demo listing",
                )

            for day in range(30):
                amount = price + (day % 7) - 3

                DailyPrice.objects.get_or_create(
                    crop=crop,
                    date=today - timedelta(days=day),
                    defaults={
                        "min_price": amount - 5,
                        "max_price": amount + 5,
                        "source": "MANUAL",
                    },
                )

        self.stdout.write(self.style.SUCCESS("Demo data ready"))
