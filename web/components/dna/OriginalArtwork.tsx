// Owner photographs stay as images. The detail crop, text and rules are separate
// native layers so previews and exports share one composition at the target size.
import type { RoadmapPost } from "@/lib/api";
import { usePhotoInfo } from "@/lib/dna/photoInfo";
import type { ResolvedDna } from "@/lib/dna/resolve";
import type { Stacks } from "./parts";

type Artwork = NonNullable<NonNullable<RoadmapPost["creative_direction"]>["artwork"]>;

export function OriginalArtwork({ art, url, title, brand, cta, logo, dna, stacks, width: w, height: h, top }: {
  art: Artwork; url: string; title: string; brand: string; cta?: string; logo?: string;
  dna: ResolvedDna; stacks: Stacks; width: number; height: number; top: boolean;
}) {
  const ratio = usePhotoInfo(url)?.aspect ?? w / h;
  const { ink, paper, accent, onInk, onAccent } = dna.colors;
  const direction = stacks.direction;
  const margin = w * .052;
  // Position the requested point inside a window without ever stretching the image.
  function crop(left: number, y: number, width: number, height: number, x: number, fy: number, destX: number, destY: number, zoom = 1) {
    const iw = Math.max(width, height * ratio) * zoom;
    const ih = iw / ratio;
    const dx = Math.min(0, Math.max(width-iw, destX*width - iw*x/100));
    const dy = Math.min(0, Math.max(height-ih, destY*height - ih*fy/100));
    return <div style={{ position:"absolute", overflow:"hidden", left, top:y, width, height }}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img alt="" src={url} style={{ position:"absolute", left:dx, top:dy, width:iw, height:ih, maxWidth:"none" }} />
    </div>;
  }
  const profile = art.layout === "profile" && ratio > 1.05;
  const detail = art.layout === "detail" && ratio <= 1.2 && art.focus_y < 68;
  const right = art.focus_x >= 50;
  const label = art.label.trim();
  const textWidth = profile ? w*.41 : w-margin*2;
  const size = Math.min(profile ? w*.109 : w*.138, textWidth * (profile ? 5.9 : 4.2) / Math.max(1,title.length),
    textWidth * 1.44 / Math.max(...title.split(/\s+/).map(x=>x.length)));
  const headline = <div style={{ fontFamily:stacks.display, fontWeight:dna.display.weight,
    lineHeight:1.04, letterSpacing:"-.034em", fontSize:size, textWrap:"balance", overflowWrap:"anywhere" }}>{title}</div>;
  const signature = logo ?
    // eslint-disable-next-line @next/next/no-img-element
    <img src={logo} alt="" style={{ display:"block", maxWidth:w*.23, maxHeight:w*.082, objectFit:"contain" }}/> :
    <span style={{ fontWeight:800, fontSize:Math.min(w*.034,w*.51/Math.max(1,brand.length)) }}>{brand}</span>;
  const base = {position:"absolute" as const, inset:0, background:paper, color:ink, direction};
  if (profile) {
    const height = h*.85;
    return <div style={base}>
      {crop(0,0,w,height,art.focus_x,art.focus_y,right ? .73 : .27,.36)}
      <div style={{position:"absolute",inset:0,background:`linear-gradient(to ${right?"right":"left"},${paper} 8%,${paper}ef 27%,${paper}00 58%)`}}/>
      <div style={{position:"absolute", top:margin, [right?"left":"right"]:margin}}>{signature}</div>
      <div style={{position:"absolute", [right?"left":"right"]:margin, width:textWidth, top:height*.49,transform:"translateY(-50%)"}}>
        {label && <div style={{fontWeight:700,fontSize:w*.035,color:ink,borderBottom:`5px solid ${accent}`,paddingBottom:w*.017,marginBottom:w*.025}}>{label}</div>}
        {headline}
      </div>
      <div style={{position:"absolute",top:height,left:0,right:0,bottom:0,background:ink,color:onInk,display:"flex",alignItems:"center",
        paddingInline:margin,fontSize:w*.04,fontWeight:600}}>{art.support || (cta && cta.length <= 58 ? cta : brand)}</div>
    </div>;
  }
  // An inset magnifies the chosen product feature, never a generated replacement.
  const inset = detail ? w*.29 : 0;
  const side = direction === "rtl" ? "right" : "left";
  const bottom = detail || !top;
  const near = bottom ? "bottom" : "top";
  const far = bottom ? "top" : "bottom";
  return <div style={{...base,background:ink,color:onInk}}>
    {crop(side==="right"?0:inset,0,w-inset,h,art.focus_x,art.focus_y,.5,art.focus_y/100)}
    {detail && crop(side==="right"?w-inset:0,0,inset,h*.41,art.detail_x,art.detail_y,.5,.38,3.25)}
    <div style={{position:"absolute",inset:0,background:`linear-gradient(to ${near}, transparent 36%,${ink}cc 76%,${ink} 100%)`}}/>
    <div style={{position:"absolute",[far]:margin,[side]:margin+inset,background:paper,color:ink,padding:"0.35em 0.7em"}}>{signature}</div>
    <div style={{position:"absolute",[near]:h*.175,left:margin,right:margin,color:onInk}}>{headline}</div>
    <div style={{position:"absolute",[near]:h*.056,left:margin,right:margin,display:"flex",justifyContent:"space-between",
      alignItems:"center",gap:margin,fontSize:w*.033,fontWeight:600, borderTop:`3px solid ${accent}`,paddingTop:w*.021}}>
      <span>{label || brand}</span>
      {art.support && <span style={{color:onAccent,background:accent,padding:"0.2em 0.45em"}}>{art.support}</span>}
    </div>
  </div>;
}
