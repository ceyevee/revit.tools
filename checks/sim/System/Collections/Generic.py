class _List(list):
    def Add(s, x): s.append(x)
    @property
    def Count(s): return len(s)
class _L(object):
    def __getitem__(s, t): return lambda items=(): _List(items)
List = _L()
