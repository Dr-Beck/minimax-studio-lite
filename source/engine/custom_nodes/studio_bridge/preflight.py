"""Preflight checks on ComfyUI's /prompt validation path."""
import inspect

_WIDGETS = {'STRING', 'INT', 'FLOAT', 'BOOLEAN', 'COMBO', '*'}
_RESOURCE_TYPES = {'IMAGE', 'MASK', 'LATENT', 'VIDEO', 'AUDIO', 'MODEL', 'CLIP',
                   'VAE', 'CONDITIONING', 'CONTROL_NET', 'CLIP_VISION', 'CLIP_VISION_OUTPUT'}


def install():
    import execution
    import nodes
    from comfy_api.latest import _io
    from comfy_api.internal import _ComfyNodeInternal, first_real_override
    from comfy_execution.graph import get_input_info

    original = execution.validate_inputs
    if getattr(original, '_studio_preflight', False):
        return

    async def validate_inputs(prompt_id, prompt, item, validated, visiting=None):
        if item in validated:
            return validated[item]
        node = prompt[item]
        cls = nodes.NODE_CLASS_MAPPINGS[node['class_type']]
        inputs = node.get('inputs')
        if not isinstance(inputs, dict):
            result = (False, [{'type': 'studio_invalid_inputs',
                               'message': 'Node inputs must be an object.',
                               'details': f"Node {item} ({node['class_type']}), input inputs",
                               'extra_info': {'input_name': 'inputs'}}], item)
            validated[item] = result
            return result
        schema = cls.INPUT_TYPES()
        format_spec = schema.get('required', {}).get('format') if node['class_type'] == 'SaveVideo' else None
        if issubclass(cls, _ComfyNodeInternal):
            schema, _, _ = _io.get_finalized_class_inputs(schema, inputs)
            custom = first_real_override(cls, 'validate_inputs')
        else:
            custom = getattr(cls, 'VALIDATE_INPUTS', None)
        custom_spec = inspect.getfullargspec(custom) if custom is not None else None
        errors = []

        def add(name, message, value=None):
            errors.append({'type': 'studio_bad_linked_input', 'message': message,
                           'details': f"Node {item} ({node['class_type']}), input {name}",
                           'extra_info': {'input_name': name, 'received_value': value}})

        if format_spec and 'format' not in inputs and 'default' not in (format_spec[1] if len(format_spec) > 1 else {}):
            format_type, *format_options = format_spec
            options = format_options[0] if format_options else {}
            available = format_type if isinstance(format_type, list) else options.get('options', [])
            names = [x.get('key') if isinstance(x, dict) else x for x in available]
            supported = ', '.join(str(x) for x in names if x is not None)
            errors.append({'type': 'studio_savevideo_format_missing',
                           'message': 'SaveVideo format is required.' + (f' Supported formats: {supported}.' if supported else ' Check the node format options.'),
                           'details': f'Node {item} (SaveVideo), input format',
                           'extra_info': {'input_name': 'format'}})
        for name in set(schema.get('required', {})) | set(schema.get('optional', {})):
            if name not in inputs:
                continue
            value = inputs[name]
            input_type, _, options = get_input_info(cls, name, schema)
            if isinstance(value, list):
                if len(value) != 2:
                    add(name, 'Link must be [node_id, slot_index].', value)
                    continue
                source, slot = value
                if not isinstance(source, str) or source not in prompt:
                    add(name, 'Link node_id must identify an existing node.', value)
                    continue
                source_cls = nodes.NODE_CLASS_MAPPINGS.get(prompt[source].get('class_type'))
                if source_cls is None:
                    add(name, 'Link references an unknown node type.', value)
                    continue
                returns = source_cls.RETURN_TYPES
                if type(slot) is not int or slot < 0 or slot >= len(returns):
                    add(name, f'Link slot_index must be an integer from 0 to {len(returns)-1}.', value)
            elif (isinstance(input_type, str) and input_type not in _WIDGETS
                  and not input_type.startswith('COMFY_DYNAMIC')
                  and (not isinstance(value, dict) or input_type in _RESOURCE_TYPES)
                  and not (custom_spec and (name in custom_spec.args or custom_spec.varkw))
                  and 'default' not in (options or {})):
                add(name, f'Input requires a link [node_id, slot_index] for type {input_type}.', value)
        if errors:
            result = (False, errors, item)
            validated[item] = result
            return result
        return await original(prompt_id, prompt, item, validated, visiting)

    validate_inputs._studio_preflight = True
    execution.validate_inputs = validate_inputs
    original_prompt = execution.validate_prompt

    async def validate_prompt(prompt_id, prompt, partial_execution_list):
        result = await original_prompt(prompt_id, prompt, partial_execution_list)
        node_errors = result[3]
        if result[0] and any(
                error.get('type', '').startswith('studio_')
                for node in node_errors.values() for error in node.get('errors', [])):
            result = (False, {'type': 'prompt_outputs_failed_validation',
                              'message': 'Workflow preflight failed; no outputs were queued.',
                              'details': 'See node_errors for the affected inputs.',
                              'extra_info': {}}, [], node_errors)
        if not result[0] and isinstance(result[1], dict):
            result[1].setdefault('extra_info', {}).update(
                agent_guide_url='/studio/agent-guide',
                diagnostics_url=f'/studio/prompt-diagnostics/{prompt_id}',
                recovery_url=f'/studio/recovery/{prompt_id}')
            for node in node_errors.values():
                for error in node.get('errors', []):
                    error.setdefault('extra_info', {})['agent_guide_url'] = '/studio/agent-guide'
        return result

    execution.validate_prompt = validate_prompt
