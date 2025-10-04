# Makefile script with commands to generate the benchmark assembly and binaries.
# Description of the targets:
# get-challenge:  produces binary file
# clean: clean generated files, including output binaries

.PHONY: clean  get-challenge

TARGET = get-challenge

FILES = src/countermeasure.c src/initialize.c src/oracle.c src/code.c src/main.c src/random.c
FILES_INLINE = src/countermeasure.c src/initialize.c  src/main.c


INC_DIR = -I ../share -Iinclude
BIN_DIR = bin

CFLAGS = $(INC_DIR)-Wall -Wextra

getchallenge:
	@mkdir -p $(BIN_DIR)
	@clang  -DMAKE_Getchallenge $(FILES) $(CFLAGS) -o $(BIN_DIR)/$(TARGET)

#clang -c -I../share -DLAZART -Iinclude src/countermeasure.c src/initialize.c src/oracle.c src/code.c src/random.c src/main.c -Wall -Wextra 

clean: 
	@rm -rf bin
