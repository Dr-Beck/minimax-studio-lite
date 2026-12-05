"""Shared Kimodo authoring guidance for the Studio writer and agent console."""

SOURCE = "https://research.nvidia.com/labs/sil/projects/kimodo/docs/key_concepts/limitations.html"
TECHNIQUE = ("Prepare English text-to-motion captions for NVIDIA Kimodo SOMA-RP v1.2. "
    "Describe visible body actions concretely in chronological order, including requested direction, "
    "contacts, posture, number of steps and final pose. Keep the user's intent; do not invent actions. "
    "Start each caption with A person, use one or two related actions and moderate concrete detail. "
    "Make each segment self-contained: repeat the continuing grip, body side and pose when relevant. "
    "Divide a sequence into short coherent ordered segments when helpful, with continuity between poses; "
    "a transition occupies part of the following interval, so budget time for it. "
    "Use seconds for each segment; the sum must equal the supplied duration. "
    "Each segment must be 0.2 to 10 seconds and there can be at most 8 segments in Studio. "
    "Do not claim prompt text guarantees exact contacts, object placement, counts or physical accuracy: "
    "the generated preview must be reviewed. Motion captions describe the body; camera and props are separate fields.")

RULES = TECHNIQUE + ' Return only JSON: {"segments":[{"text":"English action","duration":2.0}]}.'
