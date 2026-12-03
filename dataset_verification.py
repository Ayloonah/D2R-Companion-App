import easyocr as ocr
import json
import cv2
import detect

# OCR parameters
OCR_PADDING = 200

def print_text(lines):
    """
    Print the OCR text and confidence results.
    """

    for line in lines:
        print(line[0])

    print()

def read_text(file, reader):
    """
    Read the text inside of the tooltip.
    Returns a tuple containing the tooltip, its xmin before ocr padding, and its text.
    """
    img = cv2.imread(file)        
    tooltips = detect.detect_tooltips(img)

    img_padding = OCR_PADDING * img.shape[1]  / detect.WORK_WIDTH

    text_read = []
    for tooltip in tooltips:
        xmin, ymin, xmax, ymax = tooltip
        crop_left = max(0, int(xmin - img_padding))
        crop_right = min(int(xmax + img_padding), img.shape[1])
        cropped_tooltip = img[int(ymin):int(ymax), crop_left:crop_right]
        results = reader.readtext(cropped_tooltip, width_ths=1.0)
        text_read.append((tooltip, crop_left, results))

    return text_read

def make_lines(results):
    """
    Groups text that belongs together.
    Returns a tuple containing a tooltip's merged lines of text, and each line's
    xmin, ymin, xmax, ymax.
    """

    lines = []
    for result in results:
        tl, tr, br, bl = result[0]
        half_line = ((bl[1] - tl[1]) / 2)
        line_center = tl[1] + half_line
        for line in lines:
            last = line[-1]
            ltl, ltr, lbr, lbl = last[0]
            last_center = ltl[1] + ((lbl[1] - ltl[1]) / 2)
            if abs(line_center - last_center) < half_line:
                line.append(result)
                break
        else:
            lines.append([result])

    lines.sort(key=lambda line: line[0][0][0][1])

    merged_lines = []
    for line in lines:
        
        line.sort(key=lambda fragment: fragment[0][0][0])
        
        merged_text = " ".join(piece[1] for piece in line)
        left = line[0][0][0][0]
        right = line[-1][0][1][0]
        top = min(piece[0][0][1] for piece in line)
        bottom = max(piece[0][3][1] for piece in line)

        merged = (merged_text, left, top, right, bottom)

        merged_lines.append(merged)

    return merged_lines

def main():

    # Load in the annotations from JSON
    with open("Dataset\\annotations.json", "r", encoding="utf-8") as file:
        data = json.load(file)

    files = ("Dataset\\0004_set_chest_equipped.png", "Dataset\\0016_rare_weapon_inventory.png", 
            "Dataset\\0021_rare_ring_equipped.png", "Dataset\\0127_rare_offhand_equipped.png")

    reader = ocr.Reader(["en"])

    for file in files:
        
        print(file)

        tooltips = read_text(file, reader)
        for tooltip, crop_left, results in tooltips:
            lines = make_lines(results)
            print_text(lines)
        print()

    return

if __name__ == "__main__":
    main()