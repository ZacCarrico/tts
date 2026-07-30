# tts <-> Claude Code bindings. Written by `tts --install-claude`; edit the
# installed copy under ~/.claude/tts/ or rerun the installer.
#
#   prefix + V  speak the whole last Claude response
#   prefix + S  speak just its spoken-summary block
#
# Escape stops playback. That is the daemon's global key tap, not a tmux
# binding, so nothing here has to arm or disarm it.
#
# -b (background) is essential. A foreground run-shell blocks the tmux server
# until the command returns, and this command can block on the daemon.
#
# #{pane_id} is passed explicitly because run-shell leaks the *caller's*
# $TMUX_PANE, which can name a pane on an entirely different tmux socket.
bind-key V run-shell -b "__TTS__ --claude --pane #{pane_id}"
bind-key S run-shell -b "__TTS__ --claude-summary --pane #{pane_id}"
