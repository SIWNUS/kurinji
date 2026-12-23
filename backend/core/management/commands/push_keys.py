import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Prints a new pair of keys for phone and desktop notifications."

    def handle(self, *args, **options):
        k = ec.generate_private_key(ec.SECP256R1())
        private = k.private_numbers().private_value.to_bytes(32, "big")
        public = k.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        for name, v in (("PRIVATE", private), ("PUBLIC", public)):
            self.stdout.write(f"VAPID_{name}_KEY={base64.urlsafe_b64encode(v).rstrip(b'=').decode()}")
