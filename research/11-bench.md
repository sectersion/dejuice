# Runner bench - single datapoint, own sandbox

- nproc 6, MemTotal ~3.9GB, MemAvailable ~3.1GB at test time
- CPU AMD EPYC 7B13, 2.45GHz, 3 cores 6 threads visible in container
- python 2M squares 0.39s single thread
- Cloud Run style allocation, count autoscales, do not load test
