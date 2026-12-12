"""Keep a full model on-device only when the dense working set fits."""
def dense_fits(total, free):
    return total >= 46 * 1024**3 and free >= 45 * 1024**3


def choose_blocks(total_bytes, block_count, override=None):
    if block_count < 3:
        raise ValueError('H3 block offload needs at least three blocks')
    if override is None:
        if total_bytes >= 46 * 1024**3:
            count = 0
        else:
            count = block_count - 2
    else:
        count = override
    if not 0 <= count <= block_count - 2:
        raise ValueError(f'blocks_to_swap must be 0..{block_count-2}')
    return count
