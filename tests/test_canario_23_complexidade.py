"""Canário 23: função nova com complexidade ciclomática acima de 10."""


def canario_23_complexo(x):
    if x == 0:
        return 0
    if x == 1:
        return 1
    if x == 2:
        return 2
    if x == 3:
        return 3
    if x == 4:
        return 4
    if x == 5:
        return 5
    if x == 6:
        return 6
    if x == 7:
        return 7
    if x == 8:
        return 8
    if x == 9:
        return 9
    if x == 10:
        return 10
    return -1


def test_canario_23_complexidade():
    assert canario_23_complexo(3) == 3
