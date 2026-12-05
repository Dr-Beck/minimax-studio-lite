"""Very small set of Comfy nodes whose file effects are inspected at runtime."""
from pathlib import Path


def independent(queue, project_folder):
    import nodes
    import folder_paths
    target = Path(project_folder).resolve()
    def overlaps(path):
        path = Path(path).resolve()
        return path.is_relative_to(target) or target.is_relative_to(path)
    # PreviewImage writes to Comfy's configured temp directory. Protect all
    # projects within it, including ones created during a running workflow.
    if overlaps(folder_paths.get_temp_directory()):
        return False
    with queue.mutex:
        running, pending = queue.get_current_queue()
        for item in running + pending:
            if not isinstance(item, (list, tuple)) or len(item) < 3 or not isinstance(item[2], dict):
                return False
            for node in item[2].values():
                if not isinstance(node, dict) or not isinstance(node.get('inputs'), dict):
                    return False
                kind = node.get('class_type')
                if kind == 'LoadImage' and nodes.NODE_CLASS_MAPPINGS.get(kind) is nodes.LoadImage:
                    value = node['inputs'].get('image')
                    if not isinstance(value, str):return False
                    try:
                        if overlaps(folder_paths.get_annotated_filepath(value)):return False
                    except (OSError, ValueError, TypeError):return False
                elif kind == 'PreviewImage' and nodes.NODE_CLASS_MAPPINGS.get(kind) is nodes.PreviewImage:
                    pass
                elif kind in ('StudioRawCheckpointGeneric','StudioRawCheckpointLatent',
                              'StudioRawCheckpointImage','StudioRawCheckpointAudio'):
                    from . import raw_recovery
                    # Recovery writes only below BASE. A custom override or a
                    # target overlapping that directory is not provably safe.
                    if (nodes.NODE_CLASS_MAPPINGS.get(kind) is not raw_recovery.node_classes().get(kind)
                            or overlaps(raw_recovery.BASE)):
                        return False
                    try:
                        # A pre-existing junction below BASE may redirect this
                        # prompt's hashed directory into the project.
                        if overlaps(raw_recovery.directory(node['inputs'].get('prompt_id'))):return False
                    except (OSError,ValueError,TypeError):return False
                else:
                    return False
    return True
