/** @file
 * Declaration of a fault injector model 
 * Transient faults with random offset random timing random spread
 * Precise fault for instruction skip -> bit flip for NOP
 */

#ifndef __FAULT_INJECTOR_HH__
#define __FAULT_INJECTOR_HH__

#include "params/SimObject.hh"
#include "params/FaultInjector.hh"
#include "sim/eventq.hh"
#include "sim/sim_object.hh"
#include "cpu/thread_context.hh"
#include <memory>
#include <random>
#include <string>
#include "arch/riscv/regs/int.hh"
#include "arch/riscv/regs/float.hh"
#include "cpu/base.hh"

namespace gem5{

class FaultInjector;	
struct RegisterFault {
	//For now transient fault
	RegId regNumberTarget; //fault target register
	int numBitFault; //Number of bits to fault -> random ??
	Tick tickStart;
	int bitIndex;
	std::string regClassName; //TODO check and remove

	std::string toString() const {
		std::stringstream ss;
		ss << "RegisterFault("
		<< "regNumberTarget=" << this->regNumberTarget
		<< ", numBitFault=" << this->numBitFault
		<< ", tickStart=" << this->tickStart
		<< ", bitIndex=" << this->bitIndex
		<< ", regClassName=\"" << this->regClassName << "\")";
        return ss.str();
    }

};

constexpr int MAXNUMREGS = gem5::RiscvISA::intRegClass.numRegs() + gem5::RiscvISA::floatRegClass.numRegs();

constexpr int MAXREGSIZE  = sizeof(gem5::RegVal) * 8;
class FaultInjector : public gem5::SimObject
{

	public:
		FaultInjector(const FaultInjectorParams &params);

		void flipBit(RegId idx, std::string regClass, int bitIndex);
		void flipMultiBit(gem5::RegId idx, int bitIndex, int numFaults);
		void startup() override; //needed for event processing callled when sym start
		void executeFault(const RegisterFault &fault);
	
	private: 
		RegisterFault fault;
		ThreadContext *ctx; //Context for fault injection

		double precision = 0.0;
		std::mt19937_64 rng;
		
		struct FaultEvent : public Event
		{
			FaultInjector *parent;
			RegisterFault fault;

			FaultEvent(FaultInjector *p, const RegisterFault &f)
				: parent(p), fault(f) {}

			void process() override {
				parent->executeFault(fault);
			}
		};
		std::vector<std::unique_ptr<FaultEvent>> events;

		std::vector<RegisterFault> faultListBuilder(int numFaults,
                                            Tick firstDelay,
                                            Tick tickStart,
                                            Tick delay,
                                            int numBits);

		std::vector<RegisterFault> preciseFaultListBuilder(int numFaults, 
						     Tick tickStart, 
						     Tick delay, 
						     std::string regTarget, 
						     int bitIndex, 
						     int numBits);

		
};
}
#endif //__FAULT_INJECTOR_HH__
