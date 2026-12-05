"""Per-request reasoning controls; never add instructions to the user's prompt."""
import json
import re

LEVELS = ('low', 'medium', 'xhigh')


def repeated_output(text):
    """Detect only eight consecutive exact long copies, not similar prose."""
    if not isinstance(text, str):
        return False
    for size in range(128, min(1024, len(text)//8) + 1):
        unit = text[-size:]
        if text.endswith(unit * 8) and len(set(re.findall(r'\w+', unit.casefold()))) >= 16:
            return True
    return False


def length_recovery(message, usage, context, max_tokens, thinking, attempts, *, cycle=False):
    """At most two completed-length retries; never infer a loop from length alone."""
    message = message if isinstance(message, dict) else {}
    usage = usage if isinstance(usage, dict) else {}
    answer = message.get('content') if isinstance(message.get('content'), str) else ''
    reasoning = message.get('reasoning_content') if isinstance(message.get('reasoning_content'), str) else ''
    looping = cycle or repeated_output(answer) or repeated_output(reasoning)
    classification = 'repetitive' if looping else 'content' if answer.strip() else 'reasoning_only' if reasoning.strip() else 'unknown'
    prompt_tokens = usage.get('prompt_tokens')
    diagnostic = {'classification': classification, 'content_characters': len(answer),
                  'reasoning_characters': len(reasoning), 'prompt_tokens': prompt_tokens,
                  'completion_tokens': usage.get('completion_tokens'), 'context': context,
                  'max_tokens': max_tokens, 'attempt': attempts + 1}
    if attempts >= 2:
        return diagnostic, None
    if classification in ('repetitive', 'reasoning_only', 'unknown'):
        if thinking:
            return diagnostic, {'disable_thinking': True}
        return diagnostic, {'resample': True}
    if thinking:
        return diagnostic, {'disable_thinking': True}
    return diagnostic, None


def builtin_budget(settings, thinking, user=None):
    """Native thinking stop, with a separate allowance for the final response."""
    budget = settings.get('builtin_reasoning_budget', 1000) if thinking else 0
    if thinking and user:
        try:
            packet = json.loads(user) if isinstance(user, str) else user
        except (ValueError, TypeError):
            packet = None
        if isinstance(packet, dict) and (packet.get('schema') in (
                'studio.writer.h3_prompt.v1', 'studio.writer.prompt_review.v1')
                or (packet.get('video_edit') and isinstance(packet.get('target'), dict))):
            budget = settings.get('builtin_prompt_reasoning_budget', budget)
    return {'thinking_budget_tokens': budget,
            'reasoning_budget_message': '\nThinking budget reached. Finish reasoning and give the complete final answer in the required format.\n',
            'max_tokens': -1}


def effort(settings, builtin=False):
    if builtin and not settings.get('builtin_reasoning', True):
        return 'none'
    return settings.get('builtin_reasoning_effort' if builtin else 'local_reasoning_effort', 'low')


def chat_options(level, supports_effort=True):
    options = {'chat_template_kwargs': {'enable_thinking': level != 'none'}}
    if level == 'none':
        options['reasoning_effort'] = 'none'
    elif supports_effort:
        # Older llama.cpp ignores top-level levels except none. Forward directly
        # to the embedded template as well, including Qwen3.8's native levels.
        options['reasoning_effort'] = level
        options['chat_template_kwargs']['reasoning_effort'] = level
    return options
