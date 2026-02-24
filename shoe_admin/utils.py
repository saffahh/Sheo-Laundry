import random
import string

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