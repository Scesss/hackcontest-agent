from functools import cache


def count_leq(bound, modulus):
    if bound < 0:
        return 0
    digits = tuple(map(int, str(bound)))

    @cache
    def visit(index, previous, remainder, tight):
        if index == len(digits):
            return int(remainder == 0)
        limit = digits[index] if tight else 9
        answer = 0
        for digit in range(limit + 1):
            if digit == previous:
                continue
            code_digit = 10 if previous == 10 and digit == 0 else digit
            next_remainder = (remainder + digit) % modulus
            answer += visit(
                index + 1,
                code_digit,
                next_remainder,
                tight and digit == limit and digit != 0,
            )
        return answer

    return visit(0, 10, 0, True)


if __name__ == "__main__":
    left, right, modulus = map(int, input().split())
    print(count_leq(right, modulus) - count_leq(left - 1, modulus))
