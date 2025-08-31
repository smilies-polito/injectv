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
#include <tuple>
#include <vector>
#include "arch/riscv/regs/int.hh"
#include "arch/riscv/regs/float.hh"
#include "base/trace.hh"
#include "debug/Faulter.hh"

using gem5::RegId;
using gem5::RegClass;


namespace gem5
{


FaultInjector::FaultInjector(const FaultInjectorParams &params) : SimObject(params)
{
    rng.seed(params.seed);

    ctx = params.cpu->getContext(0);

    auto faultList = faultListBuilder(params.num_faults,
                                      params.first_delay,
                                      params.tick_start,
                                      params.delay,
                                      params.num_bits);
    for (auto &rf : faultList) {
        events.emplace_back(std::make_unique<FaultEvent>(this,rf)); //Create an event for each fault
    }
}



/* Function called when the event is executed that will actually inject the fault
 *
 */

void FaultInjector::executeFault(const RegisterFault &fault)
{
    // Store the fault configuration
     DPRINTF(Faulter, "Injecting fault at tick %llu: reg=%s:%d bit=%d\n",
            curTick(), fault.regClassName, fault.regNumberTarget, fault.bitIndex);

    flipBit(fault.regNumberTarget, fault.regClassName, fault.bitIndex);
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
    //Mod the regindex to stay in reg boundary
    unsigned int regWidth = sizeof(RegVal) * 8; //Num of bits -> sizeof() (bytes * 8)
    unsigned int moduloIndex = bitIndex % regWidth; //Mod reg size
    value ^= (RegVal(1) << moduloIndex); //Create mask with shift at position the XOR with the current value
    this->ctx->setReg(idx, value); //Update the register content with the target bit flipped
    return;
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
        //&gem5::RiscvISA::vecRegClass //TODO need to complete refactor for vector registers support -> too large 
        // Missing "misc" must decide what to do
    };

    int offset = 0;
    for (const auto* regClass : regClasses) {
        int numRegs = regClass->numRegs(); //gets max number of regs for that class
        if (idx < offset + numRegs) { //if out of bounds continue to next class 
            int localIdx = idx - offset; //offset for second and so on classes
            RegId id = (*regClass)[localIdx]; //retrive RegId
            return std::make_tuple(id, regClass->name());
        }
        offset += numRegs;
    }
    //If i get here out of global register bounds -> throw exception 
    throw std::out_of_range("Global register index out of range.");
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



} // namespace gem5

