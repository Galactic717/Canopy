from canopy_core.voice import TurnCollector, classify


class FakeClock:
    def __init__(self):
        self.timers = []

    def schedule(self, delay, fn):
        timer = [fn, True]
        self.timers.append(timer)
        return timer

    def cancel(self, timer):
        timer[1] = False

    def fire(self):
        timers, self.timers = self.timers, []
        for fn, live in timers:
            if live:
                fn()


def make():
    clock, said, starts = FakeClock(), [], []
    c = TurnCollector(said.append, lambda: starts.append(1), clock.schedule, clock.cancel)
    return c, clock, said, starts


def test_transcripts_join_into_one_utterance():
    c, clock, said, starts = make()
    c.speech_started()
    c.transcript("Відкрий Edge")
    c.transcript("і знайди погоду")
    c.speech_stopped()
    clock.fire()
    assert said == ["Відкрий Edge і знайди погоду"] and starts == [1]


def test_late_transcript_after_stop_is_kept():
    c, clock, said, _ = make()
    c.speech_started()
    c.speech_stopped()
    c.transcript("погода в Києві")
    clock.fire()
    assert said == ["погода в Києві"]


def test_speaking_again_cancels_the_flush():
    c, clock, said, _ = make()
    c.speech_started()
    c.transcript("перше")
    c.speech_stopped()
    c.speech_started()
    clock.fire()
    assert said == []
    c.transcript("друге")
    c.speech_stopped()
    clock.fire()
    assert said == ["перше друге"]


def test_silence_alone_says_nothing():
    c, clock, said, _ = make()
    c.speech_started()
    c.speech_stopped()
    clock.fire()
    assert said == []


def test_classify():
    assert classify("Стоп!") == "stop"
    assert classify("stop") == "stop"
    assert classify("продовжуй") == "resume"
    assert classify("стоп, але спершу збережи") == "say"
