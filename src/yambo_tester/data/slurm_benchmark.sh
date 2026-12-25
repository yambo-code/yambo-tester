#!/bin/bash
#SBATCH --job-name=yt-{job_name}
#SBATCH --nodes={nodes}
#SBATCH --ntasks-per-node={ntasks_per_node}
#SBATCH --cpus-per-task={threads}
#SBATCH --partition={partition}
#SBATCH --account={account}
#SBATCH --qos={qos}
#SBATCH --time={time}
#SBATCH --output=slurm-%j.out
{sbatch}

# Written by yambo-tester (benchmark mode). The modules and setup of each phase
# ([benchmark.qe], [benchmark.yambo]) are applied by yambo-tester to every step.
{setup}

export OMP_NUM_THREADS={threads}
export SRUN_CPUS_PER_TASK={threads}

{cmd}
