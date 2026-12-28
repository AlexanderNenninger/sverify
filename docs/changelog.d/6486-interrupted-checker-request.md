### Two Ctrl-C within an instant no longer mix up the checker's answers

If a second Ctrl-C arrived in the fraction of a millisecond in which sverify cleaned up after a first one, and the same process went on, a request to the checker could get another request's answer. A verdict could be wrong that way, and sverify keeps verdicts on disk. 0.12.2 has this bug too. It is very unlikely, and nobody has reported it. Now sverify starts a new checker process whenever an answer may be left unread.

0.13.0 doesn't read verdicts that an earlier version stored. If you stay on an earlier version and may have hit this, delete the folder `checker` in the [proof cache](how-to-command-line.md#checking-without-running) (`~/.cache/sverify` by default) ([#6486](https://github.com/AlexanderNenninger/sverify/issues/6486)).
