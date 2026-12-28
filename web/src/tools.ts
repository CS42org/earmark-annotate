export type Tool = { id: string; icon: string; story: string; name: string; action: string; what: string };
export const IMAGE_TOOLS: Tool[] = [
  { id: "select", icon: "select", story: "select", name: "Select", action: "i.select", what: "Move or resize a shape." },
  { id: "box", icon: "box", story: "box", name: "Box", action: "i.box", what: "Drag from one corner to the other." },
  { id: "poly", icon: "poly", story: "poly", name: "Polygon", action: "i.poly", what: "Click around the object. Enter closes it." },
  { id: "brush", icon: "brush", story: "brush", name: "Brush", action: "i.brush", what: "Paint over the object, then trim with the eraser." },
  { id: "smart", icon: "smart", story: "smart", name: "Smart select", action: "i.smart", what: "Click an object and the outline finds its edge." },
  { id: "key", icon: "key", story: "key", name: "Keypoints", action: "i.key", what: "Place joints one by one. Lines connect them." },
  { id: "line", icon: "line", story: "line", name: "Line", action: "i.line", what: "Follow an edge, such as a road." },
  { id: "tag", icon: "tag", story: "tag", name: "Tags", action: "i.tag", what: "Label the whole image." },
];
export const VOICE_TOOLS: Tool[] = [
  { id: "select", icon: "select", story: "vselect", name: "Select", action: "v.select", what: "Move a segment or drag its edge." },
  { id: "seg", icon: "seg", story: "seg", name: "Segment", action: "v.seg", what: "Drag across the wave to mark a part." },
  { id: "split", icon: "split", story: "split", name: "Smart split", action: "v.split", what: "Finds the silences and makes the segments." },
  { id: "cut", icon: "cut", story: "cut", name: "Cut", action: "v.cut", what: "One segment becomes two at the playhead." },
  { id: "flag", icon: "flag", story: "flag", name: "Marker", action: "v.flag", what: "Mark a single moment." },
  { id: "freq", icon: "freq", story: "freq", name: "Frequency box", action: "v.freq", what: "Draw around one sound in the spectrogram." },
  { id: "text", icon: "text", story: "text", name: "Transcript", action: "v.text", what: "Write what was said, in step with the sound." },
  { id: "tag", icon: "tag", story: "vtag", name: "Tags", action: "v.tag", what: "Label the whole clip." },
];
