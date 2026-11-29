import type {JournalEvent} from './Journal';
export const stageColors:Record<string,string>={sowing:'#b9a17c',germination:'#b8ce76',seedling:'#83ba75',transplant:'#56a78c',vegetative:'#439b74',flowering:'#d8b65f',fruiting:'#db8869',harvest:'#b47bbc'};
export function stages(events:JournalEvent[],start:number,end:number){
 const groups=new Map<string,JournalEvent[]>();
 for(const e of events){if(!(e.kind in stageColors)&&e.kind!=='end')continue;const g=groups.get(e.cycle_id)||[];g.push(e);groups.set(e.cycle_id,g)}
 return [...groups].flatMap(([id,rows])=>{const sorted=[...rows].sort((a,b)=>a.event_date.localeCompare(b.event_date));return sorted.flatMap((e,i)=>{const next=sorted[i+1];if(e.kind==='end'||!next)return [];const a=Math.max(start,Date.parse(e.event_date+'T00:00:00Z')),b=Math.min(end,Date.parse(next.event_date+'T00:00:00Z'));return b>a?[{id,label:e.crop+' '+e.variety+' · '+e.season+' · '+id.slice(0,6),kind:e.kind,start:a,end:b}]:[]})})
}
