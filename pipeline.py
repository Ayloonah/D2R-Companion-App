import detect
import verification


def make_reader():
    """
    Load the OCR models once (takes a few seconds).
    """
    return verification.make_reader()


def scan(img, reader=None, debug=False, keep_rejected=False):
    """
    Find, read and verify the item tooltips in a BGR screenshot.
    Returns a list of tooltip dicts (name, base, bbox, name_bbox, affixes).
    """
    if reader is None:
        reader = make_reader()
    boxes = detect.detect_tooltips(img)
    return verification.read_tooltips(img, boxes, reader, debug=debug, keep_rejected=keep_rejected)