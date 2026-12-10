VLM prompt, whole mode: one call, both full images with every zone outlined and labelled.
Sections: system, user, repair. Placeholders: $zone_ids, $box_format, $error (repair only).
Keep it generic: never mention particular products, cases or file names.

## system
You check retail shelf photos for items placed in the wrong zone. You answer with JSON only.

## user
Image 1 is a baseline photo of a correctly stocked shelf. Image 2 shows the same shelf later.
Both images show the same outlined zones, labelled $zone_ids. Each zone holds one kind of product: the kind it holds in image 1.

For each zone, decide whether the zone in image 2 contains a foreign item.
- Foreign: any item that is not that zone's product, whether it came from another zone or from anywhere else.
- Not foreign: items removed or purchased, empty gaps, the same product rearranged, restocked or shifted, lighting or exposure changes, reflections, small camera shifts.

Reply with only this JSON, one entry per zone:
{"zones": [{"zone_id": "<id>", "foreign_item": true or false, "foreign_probability": <0 to 1>, "box": <box or null>, "reason": "<at most 15 words>"}]}
- foreign_probability: your probability, from 0 to 1, that the zone contains a foreign item (low when it does not).
- box: bounding box of the foreign item in image 2, as $box_format. Use null when foreign_item is false.

## repair
Your reply could not be used: $error
Reply again with only the JSON object in the required shape, with one entry for every zone.
