// POST /api/reviewDrawing { imageData, species } -> AI zookeeper review.
// Calls the user's sub2api relay (OpenAI-compatible chat/completions, vision).
// Key comes from env SUB2API_KEY only. 60s timeout, one automatic retry.
import type { VercelRequest, VercelResponse } from '@vercel/node'

const SPECIES_FEATURES: Record<string, string> = {
  cat: '尖耳朵、胡须、长尾巴',
  dog: '垂耳朵或尖耳朵、长鼻子、尾巴',
  rabbit: '长长的大耳朵、圆圆的身体、三瓣嘴',
  panda: '黑眼圈、白脸、黑耳朵、圆滚滚的身体',
  elephant: '长鼻子、大耳朵、粗腿、象牙',
  giraffe: '长脖子、身上的斑点、小角',
  lion: '蓬松的鬃毛、大圆脸、尾巴尖的毛球',
  penguin: '黑白配色、尖尖的小喙、圆肚皮、短翅膀',
  bird: '尖尖的喙、翅膀、细细的小爪子、尾羽',
  turtle: '龟壳和龟壳上的格子纹路、四只小脚、圆圆的小脑袋',
  fox: '尖耳朵、尖脸、白尾巴尖、蓬松的大尾巴',
  monkey: '圆耳朵、长尾巴、圆脸、手脚灵活的样子',
  tiger: '额头和身上的条纹、尖耳朵、长尾巴',
  zebra: '黑白条纹、马一样的身体和鬃毛',
  hippo: '大大的身体、宽宽的嘴巴、短腿',
  kangaroo: '强壮的大后腿、长尾巴、小前爪、耳朵',
  peacock: '展开的美丽尾屏、头顶的羽冠、细长的脖子',
  deer: '鹿角、细长的腿、温顺的大眼睛',
  squirrel: '蓬松的大尾巴、尖耳朵、小爪子',
  raccoon: '眼罩一样的黑斑纹、环状条纹的尾巴',
}

async function callReview(
  imageData: string,
  species: string,
  custom?: { label?: string; description?: string; kind?: string },
): Promise<{ score: number; verdict: string; comment: string; suggestion: string }> {
  const key = process.env.SUB2API_KEY
  if (!key) {
    // Local dev without a key: placeholder pass so the flow can be tested.
    // In production the key is configured; never hard-code a key here.
    return {
      score: 72,
      verdict: '本地占位审核',
      comment: '本地联调没有配置 AI 审核 key，园长先给你一个占位通过分，部署后会用真实 AI 重新打分。画得很有想法，继续加油！',
      suggestion: '部署后请园长用 AI 再认真看一次这幅画。',
    }
  }
  const isCustom = species === 'custom' && custom?.description
  const features = isCustom
    ? custom.description
    : (SPECIES_FEATURES[species] || '该动物的典型外形特征')
  const who = isCustom
    ? `用户自创的${custom.kind === 'plant' ? '植物' : '动物'}「${custom.label || '未命名'}」，用户是这样描述它的：${custom.description}`
    : `一只${species}`
  const prompt = `你是一位幽默又鼓励人的动物园园长，不是严厉的考官。请看这幅用户手绘的画，用户说它是${who}，请按${isCustom ? '用户描述的样子' : `${species}的外形特征`}打分，重点看：${features}。\n\n请只返回 JSON（不要 markdown 代码块），字段：score（0-100 的整数）、verdict（一句话评语标题，不超过 12 个字）、comment（一段 40-70 字的鼓励评语，先夸画得好的地方，再提一个小不足）、suggestion（一条 20-40 字的具体改进建议）。\n\n打分参考：画得神似、特征明显给 75-95；能认出来但特征不明显给 60-74；很难认出给 40-59；完全看不出是该动物给 20-39。不要因为画得潦草就给极低分，鼓励为主。`
  const base = 'https://sub2api.chengying-she.top/v1'
  const body = {
    model: 'gpt-5.6-sol',
    messages: [
      {
        role: 'user',
        content: [
          { type: 'text', text: prompt },
          { type: 'image_url', image_url: { url: imageData } },
        ],
      },
    ],
    max_tokens: 600,
  }
  let lastErr: Error | null = null
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const ctrl = new AbortController()
      const timer = setTimeout(() => ctrl.abort(), 60000)
      let res: Response
      try {
        res = await fetch(`${base}/chat/completions`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
          signal: ctrl.signal,
        })
      } finally {
        clearTimeout(timer)
      }
      if (!res.ok) throw new Error(`AI 服务返回 ${res.status}`)
      const data = await res.json() as { choices?: { message?: { content?: string } }[] }
      const text = data.choices?.[0]?.message?.content || ''
      const m = text.match(/\{[\s\S]*\}/)
      if (!m) throw new Error('AI 返回格式异常')
      const parsed = JSON.parse(m[0]) as { score?: unknown; verdict?: unknown; comment?: unknown; suggestion?: unknown }
      const score = Math.max(0, Math.min(100, Math.round(Number(parsed.score) || 0)))
      return {
        score,
        verdict: String(parsed.verdict || '园长看过啦'),
        comment: String(parsed.comment || ''),
        suggestion: String(parsed.suggestion || ''),
      }
    } catch (e) {
      lastErr = e instanceof Error ? e : new Error(String(e))
      await new Promise((r) => setTimeout(r, 2000))
    }
  }
  throw lastErr || new Error('AI 审核失败')
}

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' })
  const { imageData, species, customLabel, customDescription, customKind } = (req.body || {}) as { imageData?: string; species?: string; customLabel?: string; customDescription?: string; customKind?: string }
  if (!imageData || !species) return res.status(400).json({ error: '缺少 imageData 或 species' })
  if (species === 'custom' && !customDescription) {
    return res.status(400).json({ error: '自创种类需要一句话描述' })
  }
  try {
    const r = await callReview(imageData, species, { label: customLabel, description: customDescription, kind: customKind })
    return res.status(200).json({ ...r, passed: r.score >= 60 })
  } catch (e) {
    const msg = e instanceof Error ? e.message : 'AI 审核失败'
    return res.status(502).json({ error: `AI 审核失败：${msg}` })
  }
}
