# Live transcript: bench-pb15-recruiting-backend-screen

- Project: bench
- Start: 2026-03-16 10:00:00

[10:00:05] Me (en): Hi Mike, thanks for coming. The role is a backend engineer on our payments team, and today is the technical screen.
[10:00:17] Me (en): After this there is a system design round and a talk with the team lead.
[10:00:27] Other [S1] (en): Great, thanks for the overview.
[10:00:34] Me (en): The role needs experience with message queues. Tell me about a time you used one in production.
[10:00:46] Other [S1] (en): At my last job I moved our order events from cron jobs to a queue, which cut delays from minutes to seconds.
[10:01:04] Me (en): What was your own part in that, and how did you measure the delay?
[10:01:14] Other [S1] (en): I designed the consumer side and added a dashboard for the lag; median lag dropped from four minutes to three seconds.
[10:01:33] Me (en): And what went wrong along the way?
[10:01:41] Other [S1] (en): We had duplicate events at first, so I made the consumers idempotent with an event key.
[10:01:58] Me (en): Good. The role also needs on-call work. How do you handle incidents at night?
[10:02:08] Other [S1] (en): I follow the runbook, and I write a short review the next day.
[10:02:18] Me (en): Do you have kids? On-call can be hard with a family.
[10:02:26] Other [S1] (en): I would rather not go into that, I handle on-call fine.
[10:02:35] Me (en): Sure. Do you have questions for me?
[10:02:42] Other [S1] (en): How big is the payments team, and how often is on-call?
[10:02:52] Me (en): Six engineers, and each person is on call one week in six.
[10:03:02] Other [S1] (en): That sounds fair.
[10:03:09] Me (en): The next step is the system design round. We will email you by Thursday with a time.
[10:03:20] Other [S1] (en): Thanks, I will wait for the email.
[10:03:26] Me (en): Thank you, Mike, have a good day.
