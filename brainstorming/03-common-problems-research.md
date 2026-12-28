# Common interview-prep problems, and what the app does about each

Researched 28 Dec 2026 from web search results. I read search summaries, not every page in full, so treat this as a design input rather than a literature review.

**Strength** says how far to trust the claim:
- **Research**: meta-analyses or reviews of learning studies.
- **Opinion**: blogs, course vendors and community posts. Many sell prep courses.
- **You**: stated in your own brief.

| # | Problem | Strength | What the app does |
|---|---|---|---|
| 1 | No daily plan; unsure what to study when | You | Morning check-in, then a generated day: due reviews, new pattern work, design |
| 2 | Out of date with what is being asked | You | "Run research" button with four modes and source links |
| 3 | Passive study: reading or watching solutions instead of attempting them | Research (testing beats rereading), Opinion | Guide stays closed behind timed attempt and three hint levels |
| 4 | Forgetting problems solved weeks ago | Research (spaced beats massed practice) | Adaptive review queue, always first in the day |
| 5 | Pattern blindness: can solve a known problem but not recognise an unseen one | Opinion; interleaving research is mixed but strongest for problem solving | "How to spot it" per pattern, a trigger note per attempt, reviews mixed across topics, relationship canvas |
| 6 | Volume without feedback | Opinion | Mistake type on each attempt, with totals on the dashboard |
| 7 | Never practising under time pressure or aloud | Opinion | 35-minute timer, weekly mock with a rubric and AI feedback |
| 8 | Coding before understanding the problem | Opinion | First hint level is about restating and spotting, not code |
| 9 | Senior candidates over-prepare coding and neglect design | Opinion | Weeks 3-4 shift to about 4h a day of design |
| 10 | Design rounds: diving into detail too early, not justifying choices, letting the interviewer drive | Opinion | Fixed answer structure with trade-offs, and a rubric that scores them |
| 11 | Falling behind, then abandoning the plan | Design judgement, no source | Weekly light day, automatic replanning, visible ahead/behind status |

## What the learning research supports, and its limits

- Practice tests beat rereading. One classroom meta-analysis reports a moderate effect (Hedges' g = 0.50) with high variation between studies. The benefit can vanish when the learner cannot retrieve the answer and gets no feedback, which is why hints and guides follow a failed attempt.
- Spaced practice beat massed practice in a recent meta-analysis (g = 0.74). The best gap depends on how far away the final test is, so review intervals are held to 14 days at most until the 27 Jan target.
- Interleaving is not uniformly helpful and can reverse. New material is therefore studied one pattern at a time, and only reviews are mixed.

## What I could not establish

- No trustworthy measurement of how often each pattern is asked. Published rankings are self-reported, mostly by course vendors, and disagree with each other. The pattern tiers in this app are a reasoned judgement, not measured data, and can be changed in the app.
- No reliable list of the most-asked senior design questions for 2026.

## Sources

Learning research:
- https://pmc.ncbi.nlm.nih.gov/articles/PMC10950551
- https://link.springer.com/article/10.1186/s41235-017-0087-y
- https://www.nature.com/articles/s44159-022-00089-1
- https://learninglab.psych.purdue.edu/downloads/2024/2024_Karpicke_ODay_Oxford_Handbook.pdf
- https://cei.umn.edu/teaching-resources/leveraging-learning-sciences/spaced-and-interleaved-practice-improves-recall

Interview prep, opinion:
- https://dev.to/alex_hunter_44f4c9ed6671e/what-mistakes-should-i-avoid-when-learning-algorithms-for-interviews-7-pitfalls-that-waste-months-1gph
- https://www.freecodecamp.org/news/how-to-make-progress-while-studying-for-coding-interviews-894c320bfa74/
- https://www.educative.io/blog/coding-interviews-mistakes
- https://levelup.gitconnected.com/the-senior-interview-loop-has-six-rounds-you-prepared-for-the-one-you-enjoy-a274a76f16c4
- https://www.educative.io/blog/six-common-system-design-interview-mistakes
- https://interviewing.io/guides/system-design-interview

Pattern frequency, opinion:
- https://dglearning.substack.com/p/the-12-coding-patterns-that-cover
- https://dev.to/dipuoec/i-analyzed-1000-technical-interview-questions-here-are-the-20-most-common-patterns-17fo
- https://www.educative.io/blog/coding-interview-leetcode-patterns
