# Notes

## Data Gathering

The original plan was to work with a dataset of 150 images. Out of these, 105 were going to be for the training set and 45 were going to be for the test set. Fifteen from the 150 images were not going to contain an item tooltip so that they may be used to measure false positives. From those 15 images, ten were going to be part of the training set and five were going to be included in the test set.

In actuality, we ended up with a total of 160 images, 10 of which reflect items created using an offline game save editor to help save time. The latter still reflect accurate data even though they were not organically found during gameplay. Our final count for the training set was of 108 while it was of 52 for the testing set, with them containing 11 and 5 negative images respectively.

It is good to keep in mind that the scope of this companion app is to keep track of the equipment and items needed for a specific character build. As such, we are building a pipeline that will look at the following tooltips:

- Any equippable equipment, such as helmets, chest pieces, gloves, boots, amulets, rings, belts, weapons, and ammunition
- Charms, which are usually kept in a player's inventory
- Jewels, which have random stat values
- We will also make sure to track gems, runes, and other miscellaneous items, though for those, as their stats are predefined or irrelevant, only the item name will be considered.

The in-game screenshots were taken with these settings:

- Resolution: 2560x1440
- Display mode: Fullscreen
- Resolution scale: 100
- NVIDIA DLSS: Quality
- Sharpening: 6
- Anti-aliasing: Off
- Dynamic resolution scaling: Off
- Large font mode: Off
- Show Item Tooltip Button Prompts: On
- Color Blind: Off
- Show Items: Toggle
- Automap: Mini Map Right, custom opacity 80
- Chat font size / background: Large / off
- Show Clock, orb text: On
- Graphic preset: Very High
- Brightness: no value shown, but slider at around 40% and remained unchanged for all screenshots

The JSON file, which will hold the ground truth information, will follow this template:
{
"image": "",
"resolution": [2560, 1440],
"split": "",
"background": "",
"tooltips": [
{
"bbox": null,
"rarity": null,
"name": "",
"base": null,
"base_lines": [],
"slot": "",
"affixes": [],
"set": null,
"runes": null,
"ethereal": false,
"sockets": 0
}
],
"notes": ""
}

It is good to note that item comparison is available while holding Shift. It is used in some screenshots, and those images have two to three entries in tooltips. This will be mentioned in the notes for that entry.

Here is each piece of information explained, with the potential values it will hold:

- image: The image file name in the format "0001_rarity_slot_background.png", with the mention of "ethereal" being added in when applicable
- resolution: Game resolution, which is 2560x1440 for all of these images
  - Although this is the correct resolution, nine of the dataset screenshots were a few pixels smaller due to cropping during capture
- split: Whether the image is part of the train or test set
- background: Information on where the tooltip is shown
  - Potential values: inventory, equipped, stash, shop, cube, mercenary
  - For the 16 negatives, gives a free-text description of what is displayed on screen
- bbox: Coordinates of the bounds of the tooltip in the format [xmin, ymin, xmax, ymax]
- rarity: Item rarity
  - Potential values: normal, magic, rare, set, unique, crafted, runeword, null
  - Null only applies for runes, gems and miscellaneous items
- name: Item name
- base: Item base
  - Value examples: Bramble Mitts, Grand Matron Bow, Mage Plate, Grand Crown, Ring, null
  - Null always applies for normal, magic, and unidentified items as the item's name includes it
- base_lines: Item's built-in information
  - Value examples: Cost: 112, Required Strength: 101, Required Level: 45, Durability: 53 of 60, Defense: 191
- slot:
  - Potential values: weapon, offhand, helm, gloves, boots, belt, ring, amulet, chest, charm, gem, rune, jewel, misc
- affixes: Item's affixes/attributes
  - Value examples: +2 to Combat Skills (Barbarian Only), +124% Enhanced Defense, +34% Faster Cast Rate, +11 to All Attributes, All Resistances +18, 21% Better Chance of Getting Magic Items
- set: If the item is part of a set, the set's name, bonuses, and items, null otherwise
  - Example of a set item: Death's Touch
    - set_name: Death's Disguise
    - set_bonuses: +8% Life Steal (2 Items), +8% Life Steal, 40% Bonus to Attack Rating, All Resistances +25, +10 to Minimum Damage
    - set_items: Death's Touch, Death's Guard, Death's Hand
- runes: The name of the runes used to make this item's runeword
  - Value examples: JahIthBer, RalTirTalSol, TirTalAmn, IthElEth
- ethereal: Whether or not the item is ethereal, stored as a boolean
- sockets: Number of sockets an item has, represented by an integer
- notes: Used to describe anything unusual about the screen's contents

To get the values for the bounding boxes, we have made use of LabelImg. We manually drew the bounding boxes around where the tooltips were inside of the screenshots, and the tool saved the data in PascalVOC XML format.

In this step, Claude AI was used in the following ways:

- It generated a screenshot tracking tool so that we could accurately keep track of the various types of screenshots that were taken versus those that were still needed.
- It extracted the data from the tracker to get us started with the dataset annotation.
- It extracted the bounding box values from the generated XML files to add them to the JSON annotations.
- It verified the manual annotations to ensure that no mistakes had slipped in. This was manually verified afterwards as well.
- It identified gaps in the dataset which led to further data collection.
- It assisted with information gathering to better understand the tools and languages used.

## Tooltip Detection

In order to detect the tooltips, we decided to make use of edge detection and thresholding. The first thing of note when looking at tooltips in Diablo 2: Resurrected is that they are rectangular with a black semi-transparent background. This also applies to other UI elements, so it is not sufficient by itself, but it allows us to pinpoint potential locations to look at easily.

To get us started, we first converted screenshots four to seven to greyscale and looked at the median pixel value inside of the tooltip area. We used this value to choose a threshold which was then applied to the image: anything lower than the threshold was turned white, and everything else was turned black. This allowed us to realize that the semi-transparency of the tooltips caused background items to seep through, and that might be problematic when trying to find the tooltip's location.

We tried morphological closing to fill in the spots left behind by the background elements and then drawing a box around the tooltip, but the tooltips ended up being merged with dark parts of the background, meaning that the boxes were covering more than just the tooltip. This caused us to drop this approach.

Our next attempt at detecting the tooltips consisted of using Canny to find all of the edges inside of our greyscale screenshots. We were mostly able to observe the tooltips in this way, but the results were still very messy, and some tooltip edges were getting mixed up with the surrounding elements. We tried using morphological opening with long 100×1 and 1×100 kernels to isolate the horizontal and vertical lines in an effort to get rid of the clutter, and although this caused a lot of the UI to be captured as well, it seemed promising.

For the edges to be more visible and for us to be able to see unbroken lines in the produced images, we tried dilating the edges previously found before isolating the straight edges. We then filtered out any results that had too small of an area as well as anything too bright and drew a box around the tooltip. However, no matter the values we used, while some tooltips were being properly captured, most were either not fully detected or not detected at all, with random UI elements getting a bounding box as well. This was caused by the tooltips' transparency as well as them having no border, making it hard to isolate them properly. We therefore dropped this approach as well.

By this point, we considered our options and figured it would potentially be easier to instead use the tooltips' text to find the tooltip itself. This is therefore what we set out to do.

Before anything, we first decided to integrate a resizing step so that no matter the user's resolution, we would be looking at images of the same size. We settled on 1920x1080 as our resolution of choice. This also fixed the sizing issues with the nine slightly smaller screenshots.

Then, so that we may more easily find the text in our screenshots, because it is one of the brightest elements, we started by reducing the number of channels from three to one, only keeping the highest of the three RGB values. This allowed us to better detect the blue colored text which might have gotten lost using grayscale. We set a threshold at 95 and also set out to closed the letters with a 25x3 kernel so that lines of text turned into a blob. We found those blobs' contours and stored any that were of a height and width fitting a line of text (height between 10 and 25 pixels with width to height ratio of more than 4) into a list which we sorted by y value.

We grouped these potential lines of text into groups based on their location on the screen. If a line was within 80 pixels of another in y and centered within 15 pixels of the same x of it, we determined it was part of the same tooltip and therefore grouped them together. With that done, we discarded any group with only a single line of text, added a 10 pixel padding all around, and were left with our potential tooltip locations.

To determine if this was a good approach, after our initial test on a sample of four screenshots, we ran the code on the whole training set and ended up with the following results:

- True Positives: 103
- False Positives: 45
- False Negatives: 3
- Negative images with nothing detected: 2
- Precision: 0.6959
- Recall: 0.9717
- F1: 0.8110
- Mean IoU: 0.8799

It is good to note that these statistics were obtained using an IoU threshold of 0.5 with one-to-one matching on our training set of 108 images only.

The results showed that this approach was the most promising, with 103 out of 106 tooltips found, leaving us with a recall of 97%. We however ended up with a higher number of false positives than we would have liked, with 9 of the 11 negatives getting at least one detected tooltip, and sought to find a way to reduce them.

Looking at our contoured screenshots, we found that the following situations caused the most false positives to be triggered:

- Ground item labels and NPC names
- Mercenary and character stat labels
- Various UI elements displayed as lines, such as the stamina bar, dividers, stash page selector, and gold box
- Chat and message of the day

Additionally, we could see the missed tooltips were either caused by a tooltip being split in two (screenshot #0027), or the detected tooltip size being smaller than the actual tooltip size (screenshots #0124 and #0127).

To resolve this, we decided to first calculate a detected tooltip's line count and median darkness value to decide on accurate thresholds to use instead of guessing like we did the first time around.

Analyzing the results showed us the following:

- TP median darkness avg value: 6.6311
- TP median darkness min/max values: 2.0/13.0
- TP lines avg value: 10.6893
- TP lines min/max values: 2/22
- FP median darkness avg value: 15.7111
- FP median darkness min/max values: 2.0/65.0
- FP lines avg value: 2.5778
- FP lines min/max values: 2/11

Using this data, we decided to settle on the following as initial values:

- Discard anything with a median darkness value higher than 13
- Keep the 2 lines minimum and do not implement a maximum number of lines

Anything less would risk causing us to lose our true positives.

Then, we went ahead and applied the following fixes:

- To avoid detected tooltip regions being too narrow or small, add region growing based on surrounding pixel values.
- Merge vertically aligned detected tooltips if the median darkness value of the region between them fits our threshold to avoid splitting.

When it comes to region growing, we initially figured only horizontal region growing would be necessary, but we quickly realized that item names were getting cropped out. Therefore, we also applied vertical region growing, and we could confirm that this improved our results.

As we implemented both fixes, we tested along the way, and noticed that some of the values we had chosen were causing false positives and negatives. In the end, the following parameters gave us the best results:

- Threshold of 95
- 25×3 closing kernel
- Only keep blobs of height 10–25 pixels with a width to height ratio > 4
- Group blobs with less than an 80 pixel vertical gap, with a 15 pixel center tolerance, and at least 2 lines
- Merge tooltips with centers within 15 pixels of each other, a gap of no more than 200 pixels, and a gap median darkness value of no more than 30
- Only keep tooltips with a median darkness value of no more than 13
- Horizontal region growing: median darkness value of no more than 17, cap growth at 115 pixels
- Vertical region growing: median darkness value of no more than 13, top cap growth at 20 pixels, bottom cap growth at 40 pixels

The final results on our training and testing sets were the following:

| Metric                            | Training | Testing |
| --------------------------------- | -------: | ------: |
| True positives                    |      104 |      51 |
| False positives                   |       19 |       2 |
| False negatives                   |        2 |       0 |
| Negative images with no detection |        7 |       3 |
| Precision                         |   0.8455 |  0.9623 |
| Recall                            |   0.9811 |  1.0000 |
| F1                                |   0.9083 |  0.9808 |
| Mean IoU                          |   0.9471 |  0.9405 |

We were worried about potential overfitting since certain parameter tweaks only improved the results on one or two images, but the results we obtained on our testing set were reassuring. Since the sample size on the testing set is half that of the training set, the higher test numbers likely came from the small sample size and from fewer of the scene types that cause false positives. This being said, the mean IoU being similar for both was a good sign of generalization. The two false positives also made sense, one of them being text on a dark UI and the other being a tooltip which will be discarded during verification.

Even with these fixes, we could notice the following limitations: 

- When tooltips are over bright elements, it causes the detected box to still be too narrow.
- The gap median darkness value of 30 was chosen based mostly on the results of one image.
- Some text elements will always be detected during this step and can only be discarded during verification.

In this step, Claude AI was used in the following ways:

- It helped us learn the various functions of OpenCV we were not familiar with.
- It suggested approaches and helped us troubleshoot when we hit roadblocks.
- It helped us analyze our results to better know how to improve our algorithm.
- It helped with debugging.
- It moved the code from dataset_detection.py into detect.py and evaluate_detection.py for us.
  - It kept our logic the same, though it split everything into functions and also moved the parameter values into constants defined at the top.

All code in this step is our own.

## Tooltip Verification

With the found tooltips, we set out to use OCR to look at their contents and decide whether or not it is a tooltip we care about. Initially, we were considering looking at what a tooltip contains to see if it was relevant to us, specifically looking for mentions of:

- Durability
- Unidentified
- Keep in Inventory to Gain Bonus
- Can be Inserted into Socketed Items
- Keybind information, if the setting is enabled by the user

To note, since keybind information is in all of the screenshots gathered in the scope of this project, we will not be able to test the verification without it, leaving us with a clear blind spot. There unfortunately was not enough time to collect screenshots without the keybind information to test the program with those as well.

The issue with the above method is that the tooltip information varies heavily from an item to another, and therefore, there is a possibility that something is missed. We also considered using the rarity color as a tooltip indicator, but this would not be reliable as other unrelated tooltips also use them. We therefore surmised that the best way to proceed is to use the exact item names and affixes, ideally directly taken from the game itself. 

We were able to retrieve the required details from a local game installation using a tool named CascView. It let us access the information needed, which was stored in JSON and TSV files. Using a script we made in Python, we grabbed the information we needed from the files and reformatted it in three easier to read JSON files. Because the original game files belong to Blizzard, we have not included them in the repository, but the ones that we generated are included in the data folder.

With that done, we started setting up OCR using the EasyOCR engine, with the first step being reading the text inside of the detected boxes. As we knew that some of the detected bounding boxes were narrower than the actual tooltip size, we added padding, starting with 200 pixels on each side, knowing that we may end up capturing unwanted data. As the text was not always properly grouped by line, we grouped pieces of text that belonged together with one another, and we printed out the results on a set of five tooltips to see what we had to work with.

At this point, we were having some issues, notably:

- Letters were getting swapped for lookalike characters due to the game font confusing the engine. Here are some examples:
  - The character O came back as either @, e, or 0
  - The character I came back as T or /
  - The character 1 came back as [ or /
  - The character + often disappeared
- Random spaces were added between characters, causing numbers and words to get split.
- Upper and lower case characters were random.
- The padding was grabbing neighboring tooltips, UI elements, and ground item labels.

The first thing we tested was to reduce the padding size and see if a lower value would allow for better results. While having a padding of 80 pixels or 150 pixels did allow for cleaner results, for some tooltips, it was not sufficient. We therefore decided to keep a 200-pixel padding and to weed out unnecessary text during the verification step.

To try and help read the text more accurately, we reduced the number of channels from three to one, only keeping the highest of the three RGB values, just like we did in the tooltip detection step. We also upscaled the cropped tooltip 2x to give EasyOCR more pixels to work with. We tried both fixed value and Otsu thresholding, and because EasyOCR's models were trained mostly on dark text on light backgrounds, we tested both with and without inverted pixel values. Finally, we tested with and without an allowed list of characters to avoid as many of the mismatches as possible.

Our findings from the testing were as follows:
- Fixed value thresholding of 95, no inversion, no allowed list:
  - Characters, and sometimes whole lines of text, went missing.
  - Plus symbols showed up more often than before preprocessing.
  - Some randomly added spacing was no longer an issue.
  - Some of the text was more accurate.
    - Example: FIRE RESIST 40% → +40%
- Inverting the pixels:
  - Some text came back, but so did some of the random spacing.
  - The text shown was overall more accurate.
- Switching to Otsu thresholding:
  - The threshold picked by Otsu was between 92 and 115 for the sample images.
  - Some of the background art was removed, allowing for more accurate readings.
  - Thin letters started to disappear.
- Removing inversion:
  - The thin letters came back.
  - There were more spaces showing up inside of short words.
  - Some readings were not as accurate.
    - Example: MANA → IIANA
- Adding the allowed list:
  - It allowed us to get rid of characters that never appear in tooltips, such as @ and [.
  - The characters that were previously replaced by invalid characters were now either accurate or close.
  - Some values were no longer read correctly.
    - Example: +1 read as +0
- Re-adding inversion:
  - The text read was more accurate overall.
  - Thin letters disappeared again.
  - Some values completely disappeared.
    - Example: +1 to Maximum Damage lost its value
- Switching back to fixed thresholding:
  - Thin letters and missing values came back.
  - Background art came back as well, which messed with the accuracy.

Based on the above, although the output was not perfect, because it works better on busy backgrounds which are common in the game, we decided to go with Otsu thresholding and an allowlist. It was still unclear whether inverting the pixel values was preferable, so we decided to test both on the full dataset. 

After doing so, we could see that, when the pixels were not inverted:

- More item names came back with a correct reading: 91 vs 88
- More of the affixes were exact: 94 vs 81

As using inverted pixels worsened performance, we decided not to apply the inversion.

With this done, we needed to clean up the lines of text before we could try matching them. This included:

- Uppercasing the text
- Removing extra spaces
- Fixing incorrect characters

With this done, we then were ready to match each cleaned line to an item name or a template.

In this step, Claude AI was used in the following ways:

- It helped us find the best way to extract game data.
- It assisted us with the coding of a script used in converting the game data into easier to read JSON files, programming three of its 12 functions.
- It confirmed that the generated data matches the screenshot annotations.
- It taught us about EasyOCR so that we could set up tooltip verification.
- It helped compare the results during testing so we could more easily know which parameters performed better.
- It handled all required regex expressions.
- It moved the code from dataset_verification.py into verification.py for us while keeping our logic the same.
- It helped with debugging.

## Matching and UI

As we were short on time, we were unable to write the code for this step ourselves. Claude AI handled the OCR text matching as well as the UI, for which we gave it the following instructions:

- The user should be able to enter their affix and item preferences either manually or from a copy and paste from Maxroll.com, a website players use to know which equipment they should use. 
  - When the affixes and item names are entered manually, they should autocomplete based on the data stored in our JSON files. 
  - The user should be able to enter a minimum value for the given affix.
  - The user should be able to edit imported data and remove entries if needed.
  - The user should be able to import and export this data to a JSON file.
- As we did not have time to implement a screen tracking feature, the user should instead be able to import a screenshot of the game.
  - This should be possible either through a file picker, dragging and dropping the file, or pasting the screenshot.
- An edited screenshot should be displayed with markers on the tooltips:
  - ★ next to the name if it is an exact item the player wants
  - Green dot next to an affix that meets the player's threshold, orange next to one that is below it
- In debug mode, have a side panel display each tooltip's parsed name, base and affixes with their values.
- OCR should be run in the background so the window does not freeze while EasyOCR works.

With all this in mind, Claude AI added code for matching to verification.py, and it wrote matcher.py. It also produced pipeline.py, run_dataset.py, wishlist.py, and app.py.

## Final Testing

Before testing the newly made UI, we first ran run_dataset.py against the testing set. Doing so and having Claude AI analyze the data it returned showed us that:

- 7.8% of the tooltips were discarded during verification
- 14.9% of the item names were incorrect
- 39.3% of the item bases were incorrect
- 20.8% of the affix stats were not found
- 26.8% of the affix values were not exact

Claude AI set out to improve these values while we tested the UI. We imported a sample set of character items and affixes we wanted to look out for, and scanned game screenshots to see if we could match the text accordingly. We found the following issues, which we flagged to Claude AI:

- Markers were showing in the incorrect location when there were more than one tooltip in the screenshot.
- Misunderstanding values for the item from a template caused too many markers to be applied to it.
- Skill names were being read incorrectly.
- Split words were causing mismatches.

After applying various fixes, such as only upscaling when the cropped tooltip is under 400 pixels tall and stopping the padding at neighboring tooltips, we ran run_dataset.py once more, this time against both the training and testing sets, and here are our final results:

| Metric | Train | Test |
|---|---|---|
| Screenshots / annotated tooltips | 108 / 106 | 52 / 51 |
| Tooltips detected (IoU ≥ 0.5) | 104/106 (98.1%) | 51/51 (100.0%) |
| Tooltips kept after verification | 98/106 (92.5%) | 48/51 (94.1%) |
| Real tooltips wrongly rejected | 6 | 3 |
| Junk detections removed | 9/19 (47.4%) | 2/2 (100.0%) |
| Junk kept on negative screenshots | 2 of 7 | 0 of 2 |
| Precision before → after verification | 84.6% → 90.7% | 96.2% → 100.0% |
| Item name correct | 92/98 (93.9%) | 45/48 (93.8%) |
| Base correct | 56/62 (90.3%) | 24/29 (82.8%) |
| Affixes scored (fit a template) | 375 of 400 | 174 of 185 |
| Affix stat found | 363/375 (96.8%) | 163/174 (93.7%) |
| Affix stat found with exact value | 337/375 (89.9%) | 150/174 (86.2%) |
| Matched lines that are real stats | 363/399 (91.0%) | 163/190 (85.8%) |

It is good to keep in mind that, because the fixes were made while looking at failures from both splits, the final test numbers are not a fully held-out evaluation.

We would have loved to improve on these results further, but did not have time to conduct further testing. 

## Conclusion

What we wish we had realized from the start was that the tooltip's semi-transparency and the game's custom font would both heavily complicate the detection and verification processes. The project took a lot longer than expected to complete because of it, causing us to rely more on AI than we would have liked. Nonetheless, we are happy with the work overall, and we will keep working on this program to be able to release it to the playerbase. 