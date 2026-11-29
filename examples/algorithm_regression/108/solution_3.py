def divisor_count(number):
    count = 0
    divisor = 1
    while divisor * divisor <= number:
        if number % divisor == 0:
            count += 1 if divisor * divisor == number else 2
        divisor += 2
    return count


if __name__ == "__main__":
    print(divisor_count(int(input())))
