"""Map a playback position between voices using synthesized text chunks."""


def valid_alignment(points):
    if not isinstance(points, list) or not points:
        return False
    previous_chars = previous_samples = 0
    for point in points:
        if not isinstance(point, dict):
            return False
        chars, samples = point.get('characters'), point.get('samples')
        if (type(chars) is not int or type(samples) is not int or
                chars <= previous_chars or samples <= previous_samples):
            return False
        previous_chars, previous_samples = chars, samples
    return True


def _project(fraction, points, source, target):
    value = min(1.0, max(0.0, fraction)) * points[-1][source]
    old_source = old_target = 0
    for point in points:
        end_source, end_target = point[source], point[target]
        if value <= end_source:
            within = (value - old_source) / (end_source - old_source)
            return (old_target + within * (end_target - old_target)) / points[-1][target]
        old_source, old_target = end_source, end_target
    return 1.0


def audio_to_text(fraction, points):
    return _project(fraction, points, 'samples', 'characters')


def text_to_audio(fraction, points):
    return _project(fraction, points, 'characters', 'samples')
