import easyocr as ocr
import json
import cv2
import numpy as np
import string
import re
import detect

# OCR parameters
OCR_PADDING = 200
UPSCALE_FACTOR = 2.0
ALLOWED_CHARS = string.ascii_letters + string.digits + ' +-%:\'(),./'


def print_text(lines):
    """
    Print the OCR text.
    """

    for line in lines:
        print(line[0])

    print()

def read_text(img, tooltips, reader):
    """
    Read the text inside of the tooltip.
    Returns a tuple containing the tooltip and its text.
    """

    # Calculate padding
    img_padding = OCR_PADDING * img.shape[1]  / detect.WORK_WIDTH

    # Read the tooltip text
    text_read = []
    # count = 1
    for tooltip in tooltips:
        xmin, ymin, xmax, ymax = tooltip
        
        # Crop the tooltip
        crop_left = max(0, int(xmin - img_padding))
        crop_right = min(int(xmax + img_padding), img.shape[1])
        cropped_tooltip = img[int(ymin):int(ymax), crop_left:crop_right]

        # Keep only the brightest pixel value in RGB channels to convert to 1 channel
        v_channel = np.max(cropped_tooltip, axis=2)

        # Upscale 2x
        upscaled_img = cv2.resize(v_channel, None, fx=UPSCALE_FACTOR, fy=UPSCALE_FACTOR, interpolation=cv2.INTER_CUBIC)

        # Apply Otsu thresholding
        _, mask = cv2.threshold(upscaled_img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # Read the text and store it
        results = reader.readtext(mask, width_ths=1.0, allowlist=ALLOWED_CHARS)

        # Update the box values to be in screenshots coordinates
        for result in results:
            for coords in result[0]:
                coords[0] = round((coords[0] / UPSCALE_FACTOR) + crop_left)
                coords[1] = round((coords[1] / UPSCALE_FACTOR) + ymin)

        text_read.append((tooltip, results))

        # # Save the cropped image
        # if inv:
        #     cv2.imwrite(f"Dataset/predictions/OCR_crops_dataset/OCR_crop_inv_{img_nbr}_{count}.png", mask)
        # else: 
        #     cv2.imwrite(f"Dataset/predictions/OCR_crops_dataset/OCR_crop_{img_nbr}_{count}.png", mask)
        # count += 1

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

        # Calculate the center point of a line 
        half_line = ((bl[1] - tl[1]) / 2)
        line_center = tl[1] + half_line

        # If two lines have centers within half a line height of each other, group them
        for line in lines:
            last = line[-1]
            ltl, ltr, lbr, lbl = last[0]
            last_center = ltl[1] + ((lbl[1] - ltl[1]) / 2)
            if abs(line_center - last_center) < half_line:
                line.append(result)
                break
        # Otherwise, start a new group
        else:
            lines.append([result])

    # Sort the lines by their y values
    lines.sort(key=lambda line: line[0][0][0][1])

    # Merge a line's text into a single string and update its coordinates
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

def clean_lines(lines):
    """
    Uppercases the lines, removes extra spaces, and fixes incorrect characters.
    Returns the cleaned lines.
    """

    # Clean each line of text one at a time
    cleaned_lines = []
    for line in lines:

        # Uppercase the line
        clean_line = line[0].upper()

        # Fix characters EasyOCR misreads as 1 when they sit in a number
        clean_line = re.sub(r"(?<=[+\-])\s*[I/(|]\s*(?=[\d%\s])", "1", clean_line)  # "+I0", "+ I 5", "+ /5"
        clean_line = re.sub(r"(?<=\d)I(?=[\d%])", "1", clean_line)                   # "2I%" -> "21%"
        clean_line = re.sub(r"(?<![A-Z0-9])[I|](?=\d)", "1", clean_line)              # "I0 %" -> "10 %"
        clean_line = re.sub(r"(?<= )[I(/|]$", "1", clean_line)                        # "...BY I" at the end
        clean_line = re.sub(r"(?<= )[I|](?= \d)", "1", clean_line)                    # "BY I 5" -> "BY 1 5"

        # Fix O and 0 mixed up between words and numbers
        clean_line = re.sub(r"(?<=[\d+])O(?=[\d%])", "0", clean_line)   # "1O%" -> "10%"
        clean_line = re.sub(r"(?<![\d+])0(?=[A-Z])", "O", clean_line)   # "0F" -> "OF"
        clean_line = re.sub(r"(?<=[A-Z])0(?![\d%])", "O", clean_line)   # "T0" -> "TO"

        # Join numbers split by spaces, and tidy spaces around + and %
        clean_line = re.sub(r"(?<=\d)\s+(?=\d)", "", clean_line)   # "86 3" -> "863"
        clean_line = re.sub(r"(?<=\d)\s+%", "%", clean_line)       # "15 %" -> "15%"
        clean_line = re.sub(r"\+\s+(?=\d)", "+", clean_line)       # "+ 6" -> "+6"

        # Collapse leftover runs of spaces
        clean_line = re.sub(r"\s+", " ", clean_line).strip()

        # Put the tuple in the new cleaned_lines array
        cleaned_lines.append((clean_line, line[1], line[2], line[3], line[4]))

    return cleaned_lines

def main():

    # Load in the annotations from JSON
    with open("Dataset\\annotations.json", "r", encoding="utf-8") as file:
        data = json.load(file)

    # Initialize reader
    reader = ocr.Reader(["en"])
        
    for screenshot in data:

        # If it's in the test split, skip it
        if screenshot["split"] == "train":
            continue

        # Print the file name and grab the path
        print(f"Looking at {screenshot["image"]}")
        file = "Dataset/" + screenshot["image"]

        # Load the image and grab its tooltips
        img = cv2.imread(file)
        tooltips = detect.detect_tooltips(img)
    
        # # Grab image number
        # img_nbr = screenshot["image"][:4]
        
        # Read tooltip text
        tooltip_text = read_text(img, tooltips, reader)
        # tooltip_text = read_text(img, tooltips, img_nbr, reader)

        # Make lines from the read text and print them
        for tooltip, results in tooltip_text:
            lines = make_lines(results)
            cleaned_lines = clean_lines(lines)
            print_text(cleaned_lines)

    return

if __name__ == "__main__":
    main()