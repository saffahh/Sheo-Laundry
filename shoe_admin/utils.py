import random
import string
import qrcode
import io
from django.core.files.base import ContentFile
from django.conf import settings


def generate_manager_id():
    return 'MGR-' + ''.join(random.choices(string.digits, k=6))

def generate_centre_code():
    return 'SC-' + ''.join(random.choices(string.digits, k=6))

def generate_username(full_name):
    base = full_name.lower().replace(' ', '.')
    suffix = ''.join(random.choices(string.digits, k=3))
    return f"{base}{suffix}"

def generate_password(length=10):
    chars = string.ascii_letters + string.digits + string.punctuation
    return ''.join(random.choices(chars, k=length))



def generate_qr_code(scanner_code):
    """
    Generates a QR code image that encodes the customer-facing scan URL.
    When a customer scans the physical tag, they land on /scan/<uuid>/
    and fill in their details.
    """
    url = f"{settings.SITE_URL}/scan/{scanner_code}/"

    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_H,  # High — survives damage
        box_size=10,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)

    img    = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    buffer.seek(0)

    return ContentFile(buffer.getvalue(), name=f"qr_{scanner_code}.png")


