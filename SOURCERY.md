# Review notes for Sourcery

The standing per-path rules live in `.coderabbit.yaml`, under `reviews.path_instructions`: they are the project's
rules, not only CodeRabbit's, so apply them too. `CLAUDE.md` explains the architecture and workflow; `uploadrr/CLAUDE.md`
has the rules for `uploadrr/`.

Be direct and brief. Put real bugs (behaviour, data loss, security) ahead of style. Don't ask for long comments or
guards for impossible cases.
