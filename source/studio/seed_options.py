"""Resolve a fresh seed only when a new generation is dispatched."""
import secrets
from .storage import StudioError

def validate(seed, mode):
    if mode not in ('fixed', 'random'):
        raise StudioError('Seed: выберите случайный или фиксированный.')
    if type(seed) is not int or not 0 <= seed < 2**53:
        raise StudioError('Seed: целое число от 0 до 9007199254740991.')

def resolve(scene):
    mode = scene.get('seed_mode', 'fixed')
    validate(scene['seed'], mode)
    if mode == 'random':
        previous = scene['seed']
        # Uniform over every valid seed except the previous one.
        value = secrets.randbelow(2**53 - 1)
        scene['seed'] = value + (value >= previous)
    return scene['seed']
