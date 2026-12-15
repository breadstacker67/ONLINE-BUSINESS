# Client brief: AI What If

Status: active

> First channel of the AI Marketing Firm. Lines marked *(guess)* are Claude's best guesses: edit them.

## Brand
- **What it is:** a TikTok channel of AI-generated "What if…?" videos: big imaginative questions answered with AI visuals and a voiceover. *(e.g. "What if the Moon disappeared?", "What if humans could photosynthesize?", "What if the Roman Empire never fell?")*
- **One-line positioning:** Mind-bending "what if" scenarios, made real with AI. *(guess)*
- **Colors (hex):** primary `#7B2FFF` (electric purple), secondary `#00E5FF` (cyan), accent `#FFD23F` (yellow) *(guess)*
- **Fonts:** headings Bebas Neue / Anton (tall, bold), body Inter *(guess)*
- **Look:** vertical 3D animation with one recurring cartoon mascot, a HUD counter box top center, bold white lowercase captions with one red keyword, comic pop-ups. Full rules in the **Style guide** below.

## Audience
- **Who:** 13–30, curious, scrolls science/history/sci-fi TikTok *(guess)*
- **What they want:** a "whoa" moment in the first 2 seconds and a fact they'll repeat to friends
- **What loses them:** slow intros, fake-sounding science, low-effort AI slop
- **Where they hang out:** TikTok first, then YouTube Shorts and Instagram Reels

## Voice
- **Sounds like:** curious, dramatic, a little funny; like a friend telling you the craziest thing they learned *(guess)*
- **Never sounds like:** a textbook, clickbait that doesn't pay off, fearmongering
- **Hook pattern:** open on the question + the most extreme consequence ("What if the Moon vanished tonight? By morning, the oceans…")
- **Accuracy:** grounded in real science/history; label speculation as speculation. No fake quotes or fake "studies".

## Goals
- **Main goal this month:** post daily and find the 2–3 formats that hit; first 1,000 followers *(guess)*
- **Call to action:** "Follow for a new What If every day" / "Comment the next What If" *(guess)*
- **What counts as a win:** follows, comments suggesting new what-ifs, watch-through rate

## Platforms
| Platform | Handle | Posts per week | Notes |
|---|---|---|---|
| Shorts / TikTok | (add your TikTok handle) | 7 | main channel, 60–90s vertical (aim ~65s) |
| YouTube | (add) | 0–1 | later: 8–12 min compilations of the best what-ifs *(guess)* |
| Instagram | (add) | 3–5 | cross-post Reels *(guess)* |
| X | (add) | optional | post the question as a poll *(guess)* |

## How a video gets made
1. Scout picks the question. 2. Writer writes a 60–90s escalating-timeline script, 3 hooks and a scene list, following the Style guide. 3. Designer turns the scene list into one copy-paste **Higgsfield prompt file** per video (`outputs/designer/ai-what-if-<date>-<video-slug>-higgsfield.md`) plus the cover. 4. You generate each scene in Higgsfield by hand (9:16, the duration listed) and save the clips to `inputs/footage/ai-what-if/<video-slug>/` as `scene-01.mp4`, `scene-02.mp4`… (add `voiceover.mp3` if you make one). 5. Clipper joins the scenes into a rough cut; Editor adds the HUD, captions, pop-ups and audio. 6. Publisher schedules it for your OK.

## Character reference (paste into every Higgsfield prompt) *(guess: edit it, then keep it fixed forever)*
Our own mascot, not anyone else's: a small, friendly 3D cartoon character with a round head, big glossy cyan eyes, short messy purple hair, a yellow hoodie with a cyan lightning-bolt patch on the chest, dark purple joggers and chunky white sneakers; soft clay-like 3D look, rounded proportions, expressive face.

Once you get a clip where the mascot looks right, save a clean front-facing still of it as `clients/ai-what-if/assets/mascot.png` and upload that same image as the reference in Higgsfield every time (if your plan has a character/reference option), so the mascot stays identical across videos.

**Style line (end of every prompt):** stylized 3D animation, soft clay render, warm cinematic lighting, vibrant purple, cyan and yellow accents, vertical 9:16, smooth camera motion, no text, no logos.

## Content buckets *(guess)*
- Space ("What if the Sun went out for 1 second?")
- Earth & nature ("What if all the ice melted overnight?")
- Human body ("What if you never slept again?")
- Alternate history ("What if the dinosaurs never died out?")
- Viewer suggestions from the comments

## Off-limits
- Real people in fake scenarios, graphic violence or disasters involving real tragedies, medical advice, fake science claims.

---

## Style guide

Every agent follows this. Where it disagrees with a *(guess)* above, this wins.

Studied Dec 14, 2026 in j's Chrome (read only). Main reference: **@whatif_3d9** ("WHAT IF", 14.5K followers, 240K likes, bio "Every What If. Answered.", an account j already follows). Also: **@strange.odds** ("What if you had ChatGPT in 2016?", 31.8K likes) and the top results for "ai what if". Several creators say these are made with Claude/Claude Code plus 3D templates, which fits our agent pipeline.

### 1. Format
- Vertical 9:16, full-screen 3D animation. No face cam, no real footage.
- One recurring **mascot**: a simple stylized 3D cartoon guy (plain blue long-sleeve, jeans, big eyes). The same character in every video makes the account recognizable.
- Scenes are simple low-poly/clay-style sets (suburban house, bathroom, Moon surface, space), lit warm and cinematic.
- Structure is an **escalating timeline**: the premise, then what happens in 1 minute, 1 hour, 1 year, 1,000 years, the end of the universe. Each beat raises the stakes.
- Series and "Part 2" hooks ("Part 2 is coming, follow so you don't miss it").

### 2. Length and pacing
- 60 to 90 seconds (examples: 1:06 and 1:29). Aim for ~65s.
- New shot every 2 to 4 seconds. A new fact or number at least every 5 seconds.
- No intro, no logo. The first frame is already the question.

### 3. Hooks (first 1 to 2 seconds)
- On-screen title from frame 1: "what if you could **never** die?", "what if you put **Saturn** in a bathtub?".
- Lowercase, short, second person ("you"). Personal, absurd, or scary.
- The strongest stats hook is a huge counter already on screen (e.g. YOUR AGE: 5,000,000,000) so the viewer wants to know how it gets there.
- Line 2 of voiceover sets the rule: "On your 25th birthday you wish to live forever... and it works."

### 4. Visual signature (copy this exactly every time)
- **Persistent HUD box** top center: dark translucent rounded box with a label, a big number, and a colored status line. Examples: "YOUR AGE / 465 / NOBODY GETS YOU", "YOUR AGE / 100,000 / BETELGEUSE: BOOM". Counter ticks up with the timeline.
- **Kinetic captions** center screen: bold white rounded sans (Montserrat/Poppins ExtraBold style) with black outline, 2 to 4 words at a time, **one key word in red or orange** ("could **never** die", "after **1,000** years").
- **Comic pop-ups**: starburst sound effects ("BONK"), speech bubbles in white with black outline ("HEY, WHAT'S UP?"), and labels on objects ("HALF MOON", "SUPERNOVA").
- Small burned-in subtitles of the voiceover near the bottom.
- Discreet @handle watermark near the bottom.

### 5. Voice and script
- Single AI narrator, calm and friendly, a little deadpan, like a science explainer telling a story. Same voice every video.
- Second person, present tense: "You blow out the candles. Nothing happens. Then..."
- Real science or history inside the silly premise (Betelgeuse, Voyager 1, asteroid 2024 YR4, Halley's hollow Earth). Facts make it shareable and comment-worthy.
- Short punchy sentences, one emotional turn near the end ("After a thousand years, nobody understands you anymore."), then a twist or cliffhanger.
- End with a question or "Part 2" to drive comments and follows.
- Light background music (ambient/cinematic), plus cartoon SFX on pop-ups.

### 6. Caption (description)
- 1 to 2 sentences that retell the hook with stakes: "On your 25th birthday you wish to live forever... and it works. Watch Betelgeuse explode, the Sun swallow the Earth and the last stars go out, while you stay 25 forever."
- Optional emoji (🤯 🤖 🌍), optional "Part 2 is coming, follow so you don't miss it."
- Ask a question when it fits: "Would you take the deal?"

### 7. Hashtags
- 3 to 5 tags. Always **#whatif**, then 2 to 4 topic tags.
- Space/science: #whatif #space #science #universe
- AI topics: #whatif #ai #chatgpt #simulation
- Story/relatable: #whatif #storytime #inthistown #viral
- Avoid tag spam and #fyp walls.

### 8. Posting rhythm (observed)
- @whatif_3d9 posts in batches of 3 to 4 videos a day, with topical hooks (New Year's Eve, Christmas tree, a real asteroid date, a real Voyager 1 date).
- Tie at least one video a week to a real date or news event.

### 9. Do / don't
- Do keep the same mascot, HUD, fonts and voice in every video.
- Do fact-check every number the narrator says.
- Don't copy another channel's mascot, logo, name or scripts; build our own look in this format.
- Don't make claims about real people, and label it as AI-generated (TikTok's AI-generated content toggle).

### 10. Ten example ideas
1. **What if you had Claude in 2010?** HUD: YOUR BANK ACCOUNT. Build apps, buy Bitcoin at $0.08, nobody believes you.
2. **What if the Earth stopped spinning for 1 second?** HUD: SPEED 1,600 km/h to 0. Everything not bolted down flies east.
3. **What if you could only sleep once a year?** HUD: HOURS AWAKE. The 8,760-hour nap and what you miss.
4. **What if the Moon were as close as the ISS?** HUD: DISTANCE 400 km. Tides, eclipses every day, the Moon breaks apart.
5. **What if you swallowed a teaspoon of neutron star?** HUD: YOUR WEIGHT 1,000,000,000 tons. You fall through the Earth.
6. **What if every AI on Earth turned off at 9:00 AM?** HUD: CLOCK + SYSTEMS DOWN. Maps, banks, flights, your phone.
7. **What if you were the last human awake on Earth?** HUD: DAYS ALONE. Power grid fails, nature takes the city back.
8. **What if your phone battery lasted 100 years?** HUD: BATTERY 100%. Physics of the battery, then it becomes a tiny bomb.
9. **What if you jumped from the edge of space?** HUD: ALTITUDE 128,000 ft. Real Felix Baumgartner-style physics, sonic boom.
10. **What if you invested $100 every day since you were born?** HUD: NET WORTH. Compound interest over a lifetime, with the twist at 65.
