MOD = 1_000_000_007
IDENTITY = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


def multiply(left, right):
    columns = tuple(zip(*right, strict=True))
    return tuple(
        tuple(
            sum(a * b for a, b in zip(row, col, strict=True)) % MOD for col in columns
        )
        for row in left
    )


def power(matrix, exponent):
    result = IDENTITY
    while exponent:
        if exponent & 1:
            result = multiply(result, matrix)
        matrix = multiply(matrix, matrix)
        exponent >>= 1
    return result


def term(a, b, c, first, second, index):
    if index < 0:
        reciprocal = pow(b, -1, MOD)
        matrix = ((-a * reciprocal, reciprocal, -c * reciprocal), (1, 0, 0), (0, 0, 1))
        exponent = -index
    else:
        matrix = ((0, 1, 0), (b, a, c), (0, 0, 1))
        exponent = index
    x, y, z = power(matrix, exponent % (MOD - 1))[0]
    return (x * first + y * second + z) % MOD


if __name__ == "__main__":
    a, b, c, first, second, q = map(int, input().split())
    for _ in range(q):
        print(term(a, b, c, first, second, int(input())))
