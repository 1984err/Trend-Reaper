export default function AppNav({active}:{active:"market"|"research"|"behavior"|"analyst"}){
 const items=[["market","/","Market Status"],["research","/research","Research Status"],["behavior","/behavior","Asset Behavior"],["analyst","/analyst","Hermes Analyst"]] as const;
 return <nav className="app-nav" aria-label="Trend Reaper sections">{items.map(([key,href,label])=><a key={key} className={active===key?"active":""} href={href}>{label}</a>)}</nav>
}
