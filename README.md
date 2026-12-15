# Free Claude skills that quote their source

Ten free agent skills for everyday tasks: contracts, CVs, bank statements, meeting transcripts, your own
documents, books, chess games, shop discounts, email and city walks.

They share one rule: **every claim has to point back to the text you gave it**. A contract point carries the
exact clause, a CV match carries the line from your CV, a spending total adds up to the bank rows, and anything
the text does not say is marked as not found instead of being made up.

Each skill is a single `SKILL.md` file: instructions only, nothing to install, no API keys. Each one has a
short example of the input and the answer.

![Margin Lite](images/margin-lite.png)

## The skills

| Skill | What it does | Links |
|---|---|---|
| [Atlas Lite: free walking day plan for a city](skills/atlas-lite-free-walking-day-plan-for-a-city/SKILL.md) | Ask for "one day in Rome, max 1 km between sights, museums in the morning" and get a timed walking plan grouped by neighbourhood, with lunch and a rainy-day swap. Opening hours and distances you should check are marked, never guessed silently. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/atlas-lite) · [full version](https://iustinprodan.gumroad.com/l/eoxtdd) |
| [Clause Lite: free contract explained in plain English](skills/clause-lite-free-contract-explained-in-plain-english/SKILL.md) | Paste a contract and get it in plain English - what you pay, what you must do, deadlines, penalties and one-sided terms. Every point quotes the exact sentence it comes from, so nothing is made up. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/clause-lite) · [full version](https://iustinprodan.gumroad.com/l/jiwirm) |
| [JobTrail Lite: free CV match and cover letter](skills/jobtrail-lite-free-cv-match-and-cover-letter/SKILL.md) | Paste your CV and a job ad. Your agent maps every requirement to a quote from your CV, scores the match with a fixed formula, lists the keywords you miss, and writes a cover letter from your real experience only. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/jobtrail-lite) · [full version](https://iustinprodan.gumroad.com/l/pufwga) |
| [Ledger Lite: free spending summary from a bank statement](skills/ledger-lite-free-spending-summary-from-bank-statement/SKILL.md) | Paste your bank transactions and see where your money goes, by category, with your subscriptions and biggest expenses. Every total is added up again before you see it, so numbers never come out of thin air. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/ledger-lite) · [full version](https://iustinprodan.gumroad.com/l/iumsn) |
| [Margin Lite: free spoiler-free book recap](skills/margin-lite-free-spoiler-free-book-recap/SKILL.md) | Paste the chapters you've read and ask "who is this?" or "remind me what happened" - the answers come only from those pages, never from the ending, even for famous books. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/margin-lite) · [full version](https://iustinprodan.gumroad.com/l/inhgcb) |
| [Minutes Lite: free meeting minutes from a transcript](skills/minutes-lite-free-meeting-minutes-from-transcript/SKILL.md) | Paste a meeting transcript and get minutes with decisions, action items and open questions. Every decision and action item quotes the transcript word for word, and owners or dates nobody said stay blank. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/minutes-lite) · [full version](https://iustinprodan.gumroad.com/l/aktcli) |
| [Pricewise Lite: free check whether a discount is real](skills/pricewise-lite-free-is-this-discount-real/SKILL.md) | Paste a product's price history and the "was / now" prices, and find out if the discount is real - whether the "was" price was ever charged, matches the EU 30-day lowest-price rule, or follows a price raised just before the sale. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/pricewise-lite) · [full version](https://iustinprodan.gumroad.com/l/poarnr) |
| [Rookery Lite: free chess game review from a PGN](skills/rookery-lite-free-chess-game-review-from-pgn/SKILL.md) | Paste a chess game (PGN) and get a coach-style review - the opening, the turning points, the moves to rethink and three lessons. Every move it names is checked against the game, and it says plainly when a real engine is needed. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/rookery-lite) · [full version](https://iustinprodan.gumroad.com/l/ejiklb) |
| [SecondBrain Lite: free answers from your documents, with quotes](skills/secondbrain-lite-free-answers-from-your-documents-with-quotes/SKILL.md) | Paste or attach your notes, a handbook or a report and ask questions about them. Every answer quotes the exact sentence it comes from, and anything the documents don't say is marked "not found" instead of being made up. Free, nothing to install. | [free page](https://iustinprodan.gumroad.com/l/secondbrain-lite) · [full version](https://iustinprodan.gumroad.com/l/uyoumi) |
| [Sieve Lite: free email triage](skills/sieve-lite-free-email-triage/SKILL.md) | Paste your emails and your agent sorts them into reply today, informative, newsletter and invoice, with a one-line reason for each and a short list of what needs you today. Free, nothing to install, it never sends anything. | [free page](https://iustinprodan.gumroad.com/l/sieve-lite) · [full version](https://iustinprodan.gumroad.com/l/nufpze) |

## How to use

- **Claude Code**: copy a folder from `skills/` into `~/.claude/skills/` (or `.claude/skills/` in a project).
  Claude picks it up when your request matches its description.
- **Claude.ai / Claude desktop**: zip one skill folder (the folder itself, with `SKILL.md` inside) and upload
  the zip in the Skills section of the settings. The frontmatter uses only the keys Claude.ai accepts
  (`name`, `description`, `license`, `metadata`).
- **Other agents that read `SKILL.md`** (Codex, Cursor, Gemini CLI and others): put the folder in that agent's skills
  folder, as its docs describe.
- **Any chat without skill support**: paste the contents of `SKILL.md` at the start of the conversation.

Then paste your text (the contract, the transcript, the bank rows, the PGN, the chapters you read) and ask.

## Free and full versions

These Lite skills work on text you paste. The full versions add scripts: they read PDF, Word and EPUB files,
run Stockfish on chess games, export reports, and check quotes and totals in code instead of trusting the model.
They are linked in the table above and in each `SKILL.md`. All ten full versions together:
https://iustinprodan.gumroad.com/l/all10skills

## Feedback

Found a case where a skill invents something or misses a quote? Open an issue with the input (remove anything
private) and what you expected.

## License

MIT, see [LICENSE](LICENSE).
