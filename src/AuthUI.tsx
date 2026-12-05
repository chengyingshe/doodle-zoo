import './InteractionFixes.css'
import './AuthTrust.css'
import type { Animal } from './data'
import { ReleaseButton } from './ReleaseAnimal'
import { useEffect, useState } from 'react'
import { acceptAuth, adminApi, authApi, clearTokens, type AuthResult, type OAuthPending, type User } from './api'

const errorText = (e: unknown) => e instanceof Error ? e.message : '操作失败，请稍后再试'
type AuthStatus = 'checking' | 'authenticated' | 'anonymous'

export function HeaderAuthSkeleton() {
  return <div className="account-menu auth-checking" role="status" aria-label="正在确认登录状态" aria-busy="true"><div className="account-trigger auth-skeleton" aria-hidden="true"><span className="auth-skeleton-avatar"/><b className="auth-skeleton-name"/></div></div>
}

function LoadingAuth({ label = '正在确认登录状态…' }: { label?: string }) {
  return <section className="panel auth-page auth-loading" role="status"><span className="loading-dot"/><p>{label}</p></section>
}

function CodeButton({ email, onError }: { email: string; onError: (s: string) => void }) {
  const [left, setLeft] = useState(0), [sending, setSending] = useState(false)
  useEffect(() => { if (!left) return; const t = setTimeout(() => setLeft(x => x - 1), 1000); return () => clearTimeout(t) }, [left])
  return <button className="btn" disabled={!email || left > 0 || sending} onClick={async () => { setSending(true); try { await authApi.sendCode(email); setLeft(60); window.dispatchEvent(new CustomEvent('zoo-toast', { detail: '验证码已发送，请查收邮箱' })) } catch (e) { onError(errorText(e)) } finally { setSending(false) } }}>{sending ? '发送中…' : left ? `${left} 秒后重发` : '发送验证码'}</button>
}

export function LoginModal({ onClose, onSuccess, message }: { onClose: () => void; onSuccess: (u: User) => void; message?: string }) {
  const [mode, setMode] = useState<'code' | 'password'>('code'), [email, setEmail] = useState(''), [code, setCode] = useState(''), [password, setPassword] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const done = async (p: Promise<AuthResult>) => { setBusy(true); setError(''); try { const r = await p; onSuccess(acceptAuth(r)); onClose() } catch (e) { setError(errorText(e)) } finally { setBusy(false) } }
  const oauth = async (provider: string) => { try { const { url } = await authApi.authorize(provider, 'login'); location.href = url } catch (e) { setError(errorText(e)) } }
  return <div className="modal" onClick={onClose}><div className="card auth-card" onClick={e => e.stopPropagation()}><h2>登录涂鸦动物园</h2>{message && <p className="notice">{message}</p>}<div className="auth-tabs"><button className={mode === 'code' ? 'btn active' : 'btn'} onClick={() => setMode('code')}>邮箱验证码</button><button className={mode === 'password' ? 'btn active' : 'btn'} onClick={() => setMode('password')}>邮箱密码</button></div><label>邮箱<input type="email" value={email} onChange={e => setEmail(e.target.value)}/></label>{mode === 'code' ? <><label>验证码<span className="inline-field"><input name="code" autoComplete="one-time-code" inputMode="numeric" value={code} onChange={e => setCode(e.target.value)} maxLength={6}/><CodeButton email={email} onError={setError}/></span></label><button className="btn primary" disabled={busy} onClick={() => done(authApi.verifyCode(email, code))}>验证码登录</button></> : <><label>密码<input type="password" value={password} onChange={e => setPassword(e.target.value)}/></label><button className="btn primary" disabled={busy} onClick={() => done(authApi.emailLogin(email, password))}>密码登录</button></>}<div className="oauth-row"><button className="btn" onClick={() => oauth('github')}>GitHub 登录</button><button className="btn" onClick={() => oauth('google')}>Google 登录</button></div>{error && <p className="err">{error}</p>}<button className="btn" onClick={onClose}>取消</button></div></div>
}

export function OAuthCallback({ provider, onSuccess }: { provider: string; onSuccess: (u: User) => void }) {
  const [pending, setPending] = useState<OAuthPending | null>(null), [email, setEmail] = useState(''), [code, setCode] = useState(''), [error, setError] = useState('')
  const finish = (result: AuthResult) => { const user = acceptAuth(result); onSuccess(user); location.replace('/') }
  useEffect(() => {
    const p = new URLSearchParams(location.search), c = p.get('code'), s = p.get('state')
    if (!c || !s) { setError('授权回调缺少 code 或 state'); return }
    authApi.callback(provider, c, s).then(r => { if (r.needs_email_binding) { setPending(r); setEmail(r.suggested_email || '') } else finish(r) }).catch(e => setError(errorText(e)))
  }, [provider])
  if (pending) return <section className="panel auth-page"><h2>绑定邮箱</h2><p>第三方账号未提供已验证邮箱，请验证邮箱完成登录。</p><label>邮箱<span className="inline-field"><input value={email} onChange={e => setEmail(e.target.value)}/><CodeButton email={email} onError={setError}/></span></label><label>验证码<input name="code" autoComplete="one-time-code" inputMode="numeric" value={code} onChange={e => setCode(e.target.value)} maxLength={6}/></label><button className="btn primary" onClick={() => authApi.bindEmail(pending.pending_token, email, code).then(finish).catch(e => setError(errorText(e)))}>完成绑定</button>{error && <p className="err">{error}</p>}</section>
  return <section className="panel auth-page auth-loading" role="status"><span className="loading-dot"/><h2>正在完成 {provider === 'github' ? 'GitHub' : 'Google'} 登录…</h2>{error && <><p className="err">{error}</p><a href="/">返回首页</a></>}</section>
}

function PasswordField({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  const [visible, setVisible] = useState(false)
  return <label>{label}<span className="inline-field"><input aria-label={label} type={visible ? 'text' : 'password'} autoComplete={label === '原密码' ? 'current-password' : 'new-password'} value={value} onChange={e => onChange(e.target.value)}/><button type="button" className="btn small" aria-label={`${visible ? '隐藏' : '显示'}${label}`} aria-pressed={visible} onClick={() => setVisible(!visible)}>{visible ? '隐藏' : '显示'}</button></span></label>
}
export function ProfilePage({ user, authStatus, onUser, onAnimal, animals, onRelease, canRelease }: { animals: Animal[]; onRelease: (a: Animal) => void; canRelease: (a: Animal) => boolean; user: User | null; authStatus: AuthStatus; onUser: (u: User) => void; onAnimal: (id: number) => void }) {
  const [me, setMe] = useState<User | null>(user), [linked, setLinked] = useState<any[]>([]), [nick, setNick] = useState(user?.nickname || ''), [old, setOld] = useState(''), [password, setPassword] = useState(''), [code, setCode] = useState(''), [loading, setLoading] = useState(Boolean(user))
  const [feedback, setFeedback] = useState<Record<string, { text: string; ok: boolean }>>({}), [busy, setBusy] = useState<Record<string, boolean>>({}), [hungryFirst, setHungryFirst] = useState(false)
  const report = (key: string, text: string, ok: boolean) => { setFeedback(f => ({ ...f, [key]: { text, ok } })); window.dispatchEvent(new CustomEvent('zoo-toast', { detail: text })) }
  const run = async (key: string, task: () => Promise<unknown>, message: string) => { setBusy(b => ({ ...b, [key]: true })); setFeedback(f => { const next = { ...f }; delete next[key]; return next }); try { await task(); report(key, message, true) } catch (e) { report(key, errorText(e), false) } finally { setBusy(b => ({ ...b, [key]: false })) } }
  const status = (key: string) => feedback[key] && <p className={feedback[key].ok ? 'ok' : 'err'} role="status">{feedback[key].text}</p>
  const load = () => Promise.all([authApi.me(), authApi.linked()]).then(([u, l]) => { setMe(u); setNick(u.nickname); setLinked(l) })
  useEffect(() => { setMe(user); if (authStatus === 'authenticated') { setLoading(true); load().catch(e => report('load', errorText(e), false)).finally(() => setLoading(false)) } }, [authStatus, user?.id])
  if (authStatus === 'checking' || (authStatus === 'authenticated' && loading && !me)) return <LoadingAuth/>
  if (authStatus !== 'authenticated' || !me) return <section className="panel"><h2>个人信息</h2><p>请先登录。</p></section>
  const passwordValid = password.length >= 8 && password.length <= 128, nickValid = nick.trim().length > 0 && nick.trim().length <= 80
  const expire = () => { clearTokens(); window.dispatchEvent(new CustomEvent('zoo-auth-expired', { detail: '密码已更新，请重新登录' })) }
  const passwordBusy = busy.password || busy.reset
  const sorted = hungryFirst ? [...animals].sort((a, b) => a.satiety - b.satiety) : animals
  return <section className="panel profile-page">{me.must_change_password && <div className="warning-card"><b>请修改初始密码</b><p>为了账号安全，请立即设置新密码。</p></div>}<h2>个人信息</h2>{status('load')}
    <label>昵称<input value={nick} maxLength={80} onChange={e => setNick(e.target.value)}/></label><label>邮箱<input value={me.email} readOnly/></label>
    <button className="btn primary" disabled={busy.nick || !nickValid} onClick={() => run('nick', async () => { const u = await authApi.profile(nick.trim()); setMe(u); onUser(u) }, '昵称已保存')}>{busy.nick ? '保存中…' : '保存'}</button>{!nickValid && <small className="err">昵称须为 1 到 80 个字符</small>}{status('nick')}
    <h3>账号绑定</h3>{['github', 'google'].map(p => { const item = linked.find(x => x.provider === p); return <div key={p}><div className="setting-row"><span>{p === 'github' ? 'GitHub' : 'Google'} {item?.provider_email && `(${item.provider_email})`}</span><button className="btn small" disabled={busy[p]} onClick={() => run(p, async () => { if (item) { await authApi.unlink(p); await load() } else { const { url } = await authApi.authorize(p, 'link'); location.href = url } }, item ? '已解绑' : '正在前往授权页面')}>{busy[p] ? '处理中…' : item ? '解绑' : '绑定'}</button></div>{status(p)}</div> })}
    <h3>{me.has_password ? '修改密码' : '设置密码'}</h3>{me.has_password && <PasswordField label="原密码" value={old} onChange={setOld}/>}<PasswordField label="新密码" value={password} onChange={setPassword}/>
    {!passwordValid && <small className="err">新密码须为 8 到 128 个字符</small>}{me.has_password && !old && <small className="err">请输入原密码；忘记密码可使用下方验证码重置</small>}
    <button className="btn" disabled={passwordBusy || !passwordValid || (me.has_password && !old)} onClick={() => run('password', async () => { await authApi.changePassword(old, password); expire() }, '密码已更新，请重新登录')}>{busy.password ? '更新中…' : me.has_password ? '修改密码' : '设置密码'}</button>{status('password')}
    <h3>验证码重置密码</h3><label>验证码<span className="inline-field"><input name="code" autoComplete="one-time-code" inputMode="numeric" value={code} onChange={e => setCode(e.target.value)} maxLength={6}/><CodeButton email={me.email} onError={text => report('reset', text, false)}/></span></label>
    {(!/^\d{6}$/.test(code) || !passwordValid) && <small className="err">请输入 6 位验证码，并在上方填写 8–128 位新密码</small>}
    <button className="btn" disabled={passwordBusy || !/^\d{6}$/.test(code) || !passwordValid} onClick={() => run('reset', async () => { await authApi.resetPassword(me.email, code, password); expire() }, '密码已更新，请重新登录')}>{busy.reset ? '重置中…' : '重置为上方新密码'}</button>{status('reset')}
    <h3>我的动物</h3><label className="hungry-sort"><input type="checkbox" checked={hungryFirst} onChange={e => setHungryFirst(e.target.checked)}/>最饿优先</label>
    {sorted.length ? sorted.map(a => { const mood = (a as Animal & { mood?: number }).mood; return <div className={`my-animal ${a.birthStatus !== 'born' ? 'pending-animal' : ''}`} key={a.id}>
      <button className="my-animal-open" disabled={a.birthStatus !== 'born'} onClick={() => onAnimal(a.id)}>{a.imageUrl ? <img src={a.imageUrl} alt=""/> : <span className="animal-initial" style={{ background: `hsl(${a.id * 67 % 360} 50% 36%)` }}>{a.name.slice(0, 1)}</span>}<span><b>{a.name}</b><small>{a.birthStatus !== 'born' ? '出生中…' : a.speciesLabel}</small><span className="mini-status">饱食 <meter min="0" max="100" low={35} optimum={100} value={a.satiety}/>{a.satiety < 35 && <em>饥饿</em>}</span><span className="mini-status">心情 {mood == null ? <small>暂无状态</small> : <meter min="0" max="100" low={35} optimum={100} value={mood}/>}</span></span><span>打开面板</span></button>{canRelease(a) && <ReleaseButton animal={a} onRelease={onRelease}/>}</div> }) : <p>还没有保存的动物。</p>}
  </section>
}

export function AdminLogin({ user, authStatus, onNavigate, onSuccess }: { user: User | null; authStatus: AuthStatus; onNavigate: () => void; onSuccess: (u: User) => void }) {
  const [username, setUsername] = useState(''), [password, setPassword] = useState(''), [error, setError] = useState('')
  useEffect(() => { if (authStatus === 'authenticated' && user?.role === 'admin') onNavigate() }, [authStatus, user, onNavigate])
  if (authStatus === 'checking' || user?.role === 'admin') return <LoadingAuth label="正在进入管理后台…"/>
  return <section className="panel auth-page"><h2>管理员登录</h2><label>用户名或邮箱<input value={username} onChange={e => setUsername(e.target.value)}/></label><label>密码<input type="password" value={password} onChange={e => setPassword(e.target.value)}/></label><button className="btn primary" onClick={() => authApi.adminLogin(username, password).then(r => { const u = acceptAuth(r); onSuccess(u); onNavigate() }).catch(e => setError(errorText(e)))}>登录</button>{error && <p className="err">{error}</p>}</section>
}

const formatNumber = (value: unknown) => Number(value || 0).toLocaleString('zh-CN')
function StatCards({ items }: { items: { label: string; value: unknown }[] }) {
  return <div className="stat-grid">{items.map(item => <article className="stat-card" key={item.label}><span>{item.label}</span><strong>{formatNumber(item.value)}</strong></article>)}</div>
}
function Overview({ data }: { data: any }) {
  if (!data) return <p className="admin-empty">正在加载总览…</p>
  return <><StatCards items={[{ label: '用户总数', value: data.users_total }, { label: '动物总数', value: data.animals_total }, { label: '今日新用户', value: data.today_new_users }, { label: '未认领游客动物', value: data.unclaimed_guest_animals }]}/><h3>园长 AI · 今日用量（北京时间）</h3>{(data.director_usage||[]).length?(data.director_usage||[]).map((r:any)=><div className="setting-row" key={r.kind}><span>{({briefing:'晨会简报',comment:'事件点评',chat:'访客对话'} as Record<string,string>)[r.kind]}：调用 {r.calls} 次，回退 {r.fallbacks} 次<br/><small>输入 {r.prompt_tokens??'—'} / 输出 {r.completion_tokens??'—'} token · 未回传用量 {r.usage_unknown} 次</small></span></div>):<p>今天暂无调用或回退。</p>}</>
}
function Analytics({ data }: { data: any }) {
  if (!data) return <p className="admin-empty">正在加载访问统计…</p>
  const trend = Array.isArray(data.daily_trend) ? data.daily_trend : []
  const max = Math.max(1, ...trend.map((day: any) => Number(day.visits || 0)))
  const pages = Array.isArray(data.top_pages) ? data.top_pages : []
  return <div className="analytics"><StatCards items={[{ label: '设备数', value: data.devices_total }, { label: '总访问', value: data.total_visits }, { label: '今日访问', value: data.today_visits }, { label: '今日访客', value: data.today_visitors }]}/><h3>近 30 天趋势</h3><div className="trend-chart" aria-label="近 30 天访问趋势">{trend.map((day: any) => <div className="trend-day" key={day.date} title={`${day.date}：${day.visits} 次访问，${day.visitors} 位访客`}><span className="trend-value">{day.visits}</span><i style={{ height: `${Math.max(3, Number(day.visits || 0) / max * 100)}%` }}/><time>{String(day.date).slice(5)}</time></div>)}</div><h3>热门页面</h3>{pages.length ? <div className="top-pages">{pages.map((page: any, index: number) => <div className="top-page" key={page.path}><span><b>{index + 1}</b><code>{page.path}</code></span><strong>{formatNumber(page.visits)} 次</strong></div>)}</div> : <p className="admin-empty">还没有页面访问记录。</p>}</div>
}

export function AdminPage({ user, authStatus }: { user: User | null; authStatus: AuthStatus }) {
  const [tab, setTab] = useState('overview'), [data, setData] = useState<any>(null), [q, setQ] = useState(''), [error, setError] = useState('')
  const load = () => { setError(''); setData(null); const p = tab === 'overview' ? adminApi.overview() : tab === 'users' ? adminApi.users(q) : tab === 'animals' ? adminApi.animals() : tab === 'species' ? adminApi.species() : adminApi.stats(); p.then(setData).catch(e => setError(errorText(e))) }
  useEffect(() => { if (authStatus === 'authenticated' && user?.role === 'admin') load() }, [tab, authStatus, user?.role])
  if (authStatus === 'checking') return <LoadingAuth/>
  if (user?.role !== 'admin') return <section className="panel"><p>无权访问。</p><a href="/">返回首页</a></section>
  const rows = Array.isArray(data) ? data : (data?.items || data?.users || data?.animals || data?.species || [])
  return <div className="admin-layout"><aside>{[['overview', '总览'], ['users', '用户管理'], ['animals', '动物管理'], ['species', '物种管理'], ['stats', '访问统计']].map(x => <button key={x[0]} className={tab === x[0] ? 'btn active' : 'btn'} onClick={() => setTab(x[0])}>{x[1]}</button>)}<a className="btn" href="/">返回首页</a></aside><section className="panel admin-content"><h2>{tab === 'overview' ? '总览' : tab === 'users' ? '用户管理' : tab === 'animals' ? '动物管理' : tab === 'species' ? '物种管理' : '访问统计'}</h2>{tab === 'users' && <div className="inline-field"><input value={q} onChange={e => setQ(e.target.value)} placeholder="搜索邮箱"/><button className="btn" onClick={load}>搜索</button></div>}{tab === 'overview' ? <Overview data={data}/> : tab === 'stats' ? <Analytics data={data}/> : data === null && !error ? <p className="admin-empty">正在加载…</p> : rows.map((x: any) => <div className="setting-row" key={x.id}><span><b>{x.email || x.name || x.label || `动物 #${x.id}`}</b><small>{tab==='species'?`使用 ${x.usageCount ?? x.usage_count ?? 0} 次 · 设备 ${x.createdByDevice ?? x.created_by_device ?? '未知'} · 用户 ${x.createdByUser ?? x.created_by_user ?? '未登录'} · ${new Date(x.createdAt ?? x.created_at).toLocaleString()} · ${x.isDisabled ?? x.is_disabled ? '已禁用' : '启用中'}`:<>{x.owner_email || x.nickname || ''} {x.guestCreated || x.guest_created ? ' · 游客' : ''}{tab === 'animals' ? ` · 出生状态：${({queued:'排队中',analyzing:'出生中',born:'已入园',failed:'失败'} as Record<string,string>)[x.birthStatus || x.birth_status] || x.birthStatus || x.birth_status || '已入园'}` : ''}</>}</small></span>{tab === 'users' ? <button className="btn small" onClick={() => adminApi.toggleUser(x.id).then(load)}>切换启用</button> : tab==='species'?<button className="btn small" onClick={()=>adminApi.toggleSpecies(x.id).then(load)}>{x.isDisabled ?? x.is_disabled ? '启用' : '禁用'}</button>:<button className="btn small danger" onClick={() => { if (confirm('确认删除？')) adminApi.deleteAnimal(x.id).then(load) }}>删除</button>}</div>)}{error && <p className="err">{error}</p>}</section></div>
}

export function PrivacyPage() { return <section className="panel legal"><h2>隐私说明</h2><p>为了提供账号登录、跨设备保存动物等功能，我们会收集并保存你的邮箱、昵称和账号状态。</p><p>选择 GitHub 或 Google 登录时，我们会接收第三方提供的账号标识、已验证邮箱、昵称及头像；不会获取你的第三方密码。</p><p>你上传或绘制的动物图片会存储在本站的对象存储服务中。游客添加的动物会留在动物园中继续生活，但不再属于游客；登录后可认领到自己的账号。</p><p>请勿上传包含敏感个人信息或不适宜公开展示的图片。</p></section> }
export function logout() { clearTokens(); location.href = '/' }
