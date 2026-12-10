Decision-model prompt, whole mode: one call, both full images with every zone outlined and labelled.
One yes/no ("noul") question per zone. Sections: state, question, true, false.
Placeholders: $zone_ids (state), $zone_id (question, true, false).
Keep it generic: never mention particular products, cases or file names.

## state
Image 1 is a baseline photo of a correctly stocked retail shelf. Image 2 shows the same shelf later. Both images show the same outlined zones, labelled $zone_ids. Each zone holds one kind of product: the kind it holds in image 1.

## question
Image 2 shows the same shelf as image 1, later. Does zone $zone_id in image 2 contain any item that is not the kind of product shown in zone $zone_id of image 1? Items from another zone or from anywhere else count. Removed items, empty gaps, the same product rearranged, restocked or shifted, lighting or exposure changes, reflections and small camera shifts do not count.

## true
Zone $zone_id in image 2 contains at least one item of a different kind than the product in zone $zone_id of image 1.

## false
Zone $zone_id in image 2 holds only the product from image 1, fewer of it, or nothing.
