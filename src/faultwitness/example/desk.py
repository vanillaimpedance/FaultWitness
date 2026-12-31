"""Three independent rules for a community noticeboard."""


def select(run, report):
    return report if report["run"] == run else None


def visible(published, received, now):
    return published <= now and received <= now


def may_share(permitted, consent):
    return permitted and consent
