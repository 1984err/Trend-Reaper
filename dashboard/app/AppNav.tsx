export default function AppNav({active}:{active:"overview"|"research"|"simulator"|"analyst"}){
 const items=[["overview","/","Overview"],["research","/research","Research"],["simulator","/simulator","Simulator & Alerts"],["analyst","/analyst","Hermes Analyst"]] as const;
 return <nav className="app-nav" aria-label="Trend Reaper sections">{items.map(([key,href,label])=><a key={key} className={active===key?"active":""} href={href}>{label}</a>)}</nav>
}
