/**
 * @file
 * Implementation of a fault injector model.
 * Supports transient faults with random offset, timing, and bit spread.
 */

#include "faulter/fault_injector.hh"
#include "params/FaultInjector.hh"
#include "base/logging.hh"
#include "base/random.hh"
#include "cpu/reg_class.hh"
#include "debug/DebugPrintf.hh"
#include "sim/sim_object.hh"
#include <memory>
#include <random>
#include <stdexcept>
#include <tuple>
#include <vector>
#include "arch/riscv/regs/int.hh"
#include "arch/riscv/regs/float.hh"
#include "base/trace.hh"
#include "debug/Faulter.hh"
#include "string"

using gem5::RegId;
using gem5::RegClass;

namespace gem5
{

FaultInjector::FaultInjector(const FaultInjectorParams &params) 
    : SimObject(params)
{
    // Prep for mode 2: no fault list builder -> just send 1 fault in target 
    // 1) get fault from param 
    // 2) add to events and done ??

    rng.seed(params.seed); // Seed for random generator
    ctx = params.cpu->getContext(0); // Context for injection of fault

    std::vector<RegisterFault> faultList;

    switch (params.mode) {
        case 1:
            // Configurable: can still send multiple faults in target locations
            faultList = preciseFaultListBuilder(
                params.num_faults,   // multiple faults in one run
                params.tick_start,   // first tick target
                params.delay,        // delay for second fault
                params.reg_target,
                params.bit_index,
                params.num_bits
            );
            break;

        case 0:
            faultList = faultListBuilder(
                params.num_faults,
                params.first_delay,
                params.tick_start,
                params.delay,
                params.num_bits
            );
            break;

        default:
            throw std::runtime_error(
                "FaultInjector: unexpected mode " + std::to_string(params.mode)
            );
    }

    for (auto &rf : faultList) {
        events.emplace_back(std::make_unique<FaultEvent>(this, rf));
    }
}

/* Function called when the event is executed that will actually inject the fault
 *
 */

void FaultInjector::executeFault(const RegisterFault &fault)
{
    // Store the fault configuration
     DPRINTF(Faulter, "Injecting fault at tick %llu: reg=%s:%d bit=%d numBits=%d\n",
            curTick(), fault.regClassName, fault.regNumberTarget, fault.bitIndex, fault.numBitFault);

    if (fault.numBitFault == 1 ) {
        flipBit(fault.regNumberTarget, fault.regClassName, fault.bitIndex);
    }
    else {
        flipMultiBit(fault.regNumberTarget, fault.bitIndex, fault.numBitFault);
    }
}

/* Override for startup() executed when the simulation starts
 * calls for the event planner that goes trough the fault list
 */

void FaultInjector::startup()
{
    for (auto &event : events) {
        schedule(event.get(), event->fault.tickStart);
    }
}

/* Flip bit function : 
 * Params : RegType (string), RegId, bitIndex 
 * Flips bit (bitIndex) in register (RegId) of class (RegType) //Class might not be needed
 */

void FaultInjector::flipBit(gem5::RegId idx, std::string regClass, int bitIndex ) //given regtype and index and bit index to flip -> flip bit
{
    RegVal value = this->ctx->getReg(idx); //get current value of the register
    DPRINTF(Faulter, "Current register content: %llu \n", value);
    //Mod the regindex to stay in reg boundary
    unsigned int regWidth = sizeof(RegVal) * 8; //Num of bits -> sizeof() (bytes * 8)
    unsigned int moduloIndex = bitIndex % regWidth; //Mod reg size
    value ^= (RegVal(1) << moduloIndex); //Create mask with shift at position the XOR with the current value
    this->ctx->setReg(idx, value); //Update the register content with the target bit flipped
    DPRINTF(Faulter, "Updated register content: %llu \n", value);
    return;
}

 /* Multi bit flip function:
  * Params : RegId, bitIndex
  * RegId is used as primary id 
  * bitIndex is the index of the first bit to flip, for multibit faults we use this as the first then move to the right, we only do consecutive bits
  */

void FaultInjector::flipMultiBit(gem5::RegId idx, int bitIndex, int numFaults) 
{
    if (numFaults > 8) {
        throw std::out_of_range("Max number of bitflips reached for single register");
    }

    unsigned int regWidth = sizeof(RegVal) * 8;  // bits per register
    int remainingFlips = numFaults;
    int currentBit = bitIndex;
    gem5::RegId currentIdx = idx;

    while (remainingFlips > 0) {
        // how many bits fit into this register starting at currentBit
        int startPos = currentBit % regWidth;
        int bitsLeftInReg = regWidth - startPos;
        int flipsThisReg = std::min(remainingFlips, bitsLeftInReg);

        // build the full mask in one go
        RegVal mask;
        if (flipsThisReg == regWidth) {
            // special case: flip entire register
            mask = ~RegVal(0);
        } else {
            mask = (((RegVal(1) << flipsThisReg) - 1) << startPos);
        }

        // read-modify-write once
        RegVal value = this->ctx->getReg(currentIdx);
        value ^= mask;
        this->ctx->setReg(currentIdx, value);

        // update counters
        remainingFlips -= flipsThisReg;
        currentBit += flipsThisReg;

        // if more flips left, move to next register if possible
        if (remainingFlips > 0) {
            //int nextIndex = currentIdx.index() + 1;
            //currentIdx = gem5::RegId(currentIdx.classValue(), nextIndex);
            // TODO find a way to go to the next register (not out of class)
            //currentBit = 0;
            DPRINTF(Faulter, "Flipped bits out of max reg size tick=%llu rem=%d\n",
            curTick(), remainingFlips);

        }
    }
}

/* Mapper function to map regId (global) -> regClass + regId ( for that class )
* Maps all possible classes of regs for RISCV ISA 
* as contigous array, when called i can convert from index to class 
*/

std::tuple<RegId, std::string> mapGlobalIndexToReg(int idx)
{
    const std::vector<const RegClass*> regClasses = {
        &gem5::RiscvISA::intRegClass,
        &gem5::RiscvISA::floatRegClass,
    };

    int offset = 0;
    for (const auto* regClass : regClasses) {
        int numRegs = regClass->numRegs(); //gets max number of regs for that class
        if (idx < offset + numRegs) { //if out of bounds continue to next class -> Not possible
            int localIdx = idx - offset; //offset for second and so on classes
            RegId id = (*regClass)[localIdx]; //retrive RegId
            return std::make_tuple(id, regClass->name());
        }
        offset += numRegs;
    }
    //If i get here out of global register bounds -> throw exception 
    throw std::out_of_range("Global register index out of range.");
}

/* Mapper function to map a register name string ("r3", "f7", etc.)
 * into the corresponding gem5 RegId.
 *
 * Supports: 
 *   - Integer registers: "rN" or "xN"
 *   - Floating point registers: "fN"
 */

RegId mapNameToRegId(const std::string &regName)
{
    using namespace gem5::RiscvISA;

    if (regName.empty())
        throw std::invalid_argument("Empty register name");

    char prefix = regName[0];
    int regNum = -1;

    try {
        regNum = std::stoi(regName.substr(1)); // part after prefix
    } catch (const std::exception &e) {
        throw std::invalid_argument("Invalid register name: " + regName);
    }

    switch (prefix) {
        case 'r': // or "xN" for integer regs
        case 'x':
            if (regNum < 0 || regNum >= intRegClass.numRegs()) {
                throw std::out_of_range("Integer register out of range: " + regName);
            }
            return intRegClass[regNum];

        case 'f':
            if (regNum < 0 || regNum >= floatRegClass.numRegs()) {
                throw std::out_of_range("Float register out of range: " + regName);
            }
            return floatRegClass[regNum];

        default:
            throw std::invalid_argument("Unsupported register class prefix: " + std::string(1, prefix));
    }
}

/**
 * @brief Builds a list of randomly generated transient register faults.
 *
 * Generates a sequence of `RegisterFault` entries, starting at 
 * `tickStart + firstDelay` and spaced by `delay` ticks. Each fault 
 * targets a randomly chosen register (uniform over [0, MAXNUMREGS)),
 * and a randomly chosen bit position (uniform over [0, MAXREGSIZE)).
 * 
 * @param numFaults   Number of faults to generate.
 * @param firstDelay  Delay (in ticks) before the first fault.
 * @param tickStart   Base tick time reference.
 * @param delay       Interval (in ticks) between consecutive faults.
 * @param numBits     Number of bits affected per fault (contiguous bits 
 *                    if >1; single bit flip if 1).
 * @return            List of generated `RegisterFault` objects.
 */

std::vector<RegisterFault> FaultInjector::faultListBuilder(int numFaults, Tick firstDelay, Tick tickStart, Tick delay, int numBits)
{
    std::vector<RegisterFault> faults;
    // Initial tick time
    Tick currentTick = tickStart + firstDelay;
    DPRINTF(Faulter,"Setted tick start with delay: %d\n",currentTick);
    std::uniform_int_distribution<int> regDist(0, MAXNUMREGS - 1);
    std::uniform_int_distribution<int> bitDist(0, MAXREGSIZE - 1);

    for (int i = 0; i < numFaults; ++i) {
        RegisterFault rf;
        // Set tickStart for this fault
        rf.tickStart = currentTick;
        // Uniform random global register index
        int globalIdx = regDist(rng); 
        // Map to RegId and class name (only RegId index is stored in RegisterFault)
        auto [regId, regClassName] = mapGlobalIndexToReg(globalIdx);
        rf.regNumberTarget = regId; //Need this for flipBit
        rf.regClassName = regClassName;
        // Uniform random bit index
        int bitIndex = bitDist(rng);
        rf.bitIndex = bitIndex;
        rf.numBitFault = numBits;  // Set number of bits to fault
        // For now, single-bit; multi-bit contiguous faults TODO handle 
        // TODO remove other fields
        faults.push_back(rf);
        // Increment tick for next fault
        currentTick += delay;
    }
    return faults;
}

/**
 * @brief Builds a list of precise register faults scheduled at specific ticks.
 *
 * Constructs a vector of `RegisterFault` objects, each configured to target a 
 * specific register and bit index. The faults are scheduled to occur starting 
 * from `tickStart`, with subsequent faults spaced by `delay` ticks. 
 * 
 * @param numFaults   Number of faults to generate.
 * @param tickStart   Simulation tick at which the first fault occurs.
 * @param delay       Time interval (in ticks) between consecutive faults.
 * @param regTarget   Name of the target register to inject faults into.
 * @param bitIndex    Index of the bit to corrupt in the target register.
 * @param numBits     Number of bits to fault starting from `bitIndex`.
 * 
 * @return A vector of `RegisterFault` objects representing the scheduled faults.
 */

std::vector<RegisterFault> FaultInjector::preciseFaultListBuilder(int numFaults, Tick tickStart, Tick delay, std::string regTarget, int bitIndex, int numBits)
{
    std::vector<RegisterFault> faults;

    Tick currentTick = tickStart;

    for (int i = 0; i< numFaults; i++) {
        RegisterFault rf;

        rf.tickStart = currentTick;
        currentTick = currentTick + delay;
        rf.regNumberTarget = mapNameToRegId(regTarget);
        rf.bitIndex = bitIndex;
        rf.numBitFault = numBits;
        DPRINTF(Faulter,"Resulting builded fault: %s",rf.toString());
        faults.push_back(rf);
    }
    return faults;
}


} // namespace gem5

