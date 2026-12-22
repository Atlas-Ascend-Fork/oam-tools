# Configuring User Permissions

<!-- md-trans-meta sourceCommit=df4c095b01557da045968d38d8daa462f0455a7e translatedAt=2026-12-08T02:44:26.301Z pushedAt=2026-12-21T08:21:31.840Z nl=2 -->

After [installing perf, iotop, and ltrace](./install_perf_iotop_ltrace.md), you need to configure the dependent permissions for the user. You can refer to the following steps for configuration.

The permission configuration in this chapter applies to two types of collection capabilities: `--host-sys=osrt`, which depends on the system perf, and Host-side CPU PMU counting (`--cpu-core-events` and `--os-events`). For the level requirement and adjustment method of the latter, see [perf_event_paranoid Level and Adjustment Methods](#perf_event_paranoid-level-and-adjustment-methods) at the end of this document.

1. Log in to the environment as the **root** user.
2. Run the following command to set the perf security restriction level of the original environment to 0 (that is, allow non-root users to access it).

   ```sh
   echo 0 > /proc/sys/kernel/perf_event_paranoid
   ```

   > [!NOTE] Note
   > Before running the preceding command, run `cat /proc/sys/kernel/perf_event_paranoid` to check the original value so that you can restore the environment later.

3. Run the following command to create the **msprof\_data\_collection.sh** file in the **/usr/bin/** directory.

    ```sh
    cd /usr/bin
    touch msprof_data_collection.sh
    ```

4. Add the script content to the **msprof\_data\_collection.sh** file.
    1. Open the **msprof\_data\_collection.sh** file.

        ```sh
        chmod u+wx msprof_data_collection.sh
        vi msprof_data_collection.sh
        ```

    2. Copy the following code to the **msprof\_data\_collection.sh** file.

        Ensure that the environment supports the `pstree` command.

        ```bash
        #!/bin/bash
        # This script is used to run perf/iotop/ltrace by profiling.

        command_type=$1
        command_param=$2
        script_dir="/usr/bin"
        script_name="$(basename "$0")"
        reg_int='^[1-9][0-9]{,6}$|^0$'

        function get_version(){
            if [ "${command_param}" = "perf" ] || [ "${command_param}" = "ltrace" ] || [ "${command_param}" = "iotop" ]; then
                "${command_param}" --version
            else
                printf "The value of the second parameter is incorrect, please enter the correct parameter, "
                printf "such as: perf, ltrace, iotop\n"
                exit 1
            fi
        }

        function kill_prof_cmd(){
            if [[ ${command_param} =~ ${reg_int} ]]; then
                ppid=`ps -o ppid= -p ${command_param}`
                ppid_user=$(ps -o uid -e -o pid | awk -va="${ppid}" '$2==a {print $1}')
                shell_user=`id -u ${SUDO_USER}`
                if [ "${ppid_user}" != "${shell_user}" ]; then
                    echo "UID of ${ppid} is:${ppid_user}, UID running this script is:${shell_user}"
                    exit 1
                fi
                pidLine=`pstree -T -p ${command_param}`
                pidLine=`echo $pidLine | awk 'BEGIN{ FS="(" ; RS=")" } NF>1 { print $NF }'`
                for pid in $pidLine
                    do
                        sudo kill -2 ${pid}
                    done
                exit 1
            else
                echo "Input pid:${command_param} error"
                exit 1
            fi
        }

        # The user running this script must be the same as the user that the pid process belongs to.
        function check_pid(){
            if [[ ! ${command_param} =~ ${reg_int} ]]; then
                echo "Input pid:${command_param} error"
                exit 1
            fi
            params=$(cat /proc/sys/kernel/pid_max)
            if [[ ! "$params" =~ ${reg_int} ]]; then
                echo "Get max_pid error"
                exit 1
            fi
            if [ "${command_param}" -gt "${params}" ]; then
                echo "Input pid:${command_param} gt pid_max:${params}"
                exit 1
            fi
            pid_user=$(ps -o uid -e -o pid | awk -va="${command_param}" '$2==a {print $1}')
            shell_user=`id -u ${SUDO_USER}`
            if [ "${pid_user}" != "${shell_user}" ]; then
                echo "UID of ${command_param} is:${pid_user}, UID running this script is:${shell_user}"
                exit 1
            fi
        }

        function run_prof_trace_cmd(){
            check_pid
            perf trace -T --syscalls -p "${command_param}"
        }

        function run_ltrace_cmd(){
            check_pid
            ltrace -ttt -T -e pthread_attr_init -e pthread_create -e pthread_join -e pthread_mutex_init -p "${command_param}"
        }

        function run_iotop_cmd(){
            check_pid
            iotop -b -d 0.02 -P -t -p "${command_param}"
        }

        function check_username(){
            echo "${command_param}" | grep -q -E '^[ 0-9a-zA-Z./:]*$'
            result=$?
            if [ "$result" -ne 0 ]; then
                echo "Parameter:${command_param} is invalid!"
                exit 1
            fi
            if ! id -u "${command_param}" >/dev/null 2>&1 ; then
                echo "User:${command_param} does not exist"
                exit 1
            fi
        }

        function get_cmd(){
            params=$(cat /proc/sys/kernel/pid_max)
            if [[ ! "$params" =~ ${reg_int} ]]; then
                echo "Get max_pid error"
                exit 1
            fi
            digits=1
            while ((${params}>10)); do
                let "digits++"
                ((params /= 10))
            done
            compile='[1-9]'
            arr[0]='[0-9]'
            for((i=1;i<digits;i++)); do
                compile="${compile}[0-9]"
                arr[i]=${compile}
            done
            cmd="${script_dir}/${script_name} get-version perf,${script_dir}/${script_name} get-version ltrace,${script_dir}/${script_name} get-version iotop"
            for i in "${arr[@]}"; do
                cmd="${cmd},${script_dir}/${script_name} perf $i,${script_dir}/${script_name} kill $i,${script_dir}/${script_name} ltrace $i,${script_dir}/${script_name} iotop $i"
            done
            cmd="$command_param ALL=(ALL:ALL) NOPASSWD:${cmd}"
            cmd=$(echo -e "${cmd}\nDefaults env_reset")
            echo "${cmd}"
        }

        function set_sudoers(){
            if [ -d "/etc/sudoers.d" ]; then
                if [ -f "/etc/sudoers.d/${command_param}_profiling" ]; then
                    echo "The file /etc/sudoers.d/${command_param}_profiling already exist"
                fi
                echo "${cmd}" > /etc/sudoers.d/"${command_param}"_profiling
                result=$?
                if [ "$result" -ne 0 ]; then
                    echo "Set cmd to /etc/sudoers.d/${command_param}_profiling failed!"
                    exit 1
                else
                    echo "The user permission have been configured successfully. You can find the configuration file /etc/sudoers.d/${command_param}_profiling"
                    exit
                fi
            fi
            has_add=$(cat /etc/sudoers|grep "${script_name}"|grep "${command_param}")
            if [ "${has_add}" ]; then
                echo "The configure already exist, please confirm its content is correct"
                exit
            fi
            chmod u+w /etc/sudoers
            result=$?
            if [ "$result" -ne 0 ]; then
                echo "Permission configure failed"
                exit 1
            fi
            echo "${cmd}" >> /etc/sudoers
            chmod u-w /etc/sudoers
            echo "The user permission have been configured successfully. You can find the configuration file in the /etc/sudoers."
        }

        function handle_sudoers(){
            check_username
            get_cmd
            set_sudoers
        }

        function main(){
            if [ $# -ne 2 ]; then
                echo "The number of parameters is incorrect, please enter two parameters"
                exit 1
            fi
            if [ "${command_type}" = "set-sudoers" ]; then
                echo "Run set-sudoers cmd"
                handle_sudoers
            elif [ "${command_type}" = "get-version" ]; then
                #echo "Run get-version cmd"
                get_version
            elif [ "${command_type}" = "kill" ]; then
                #echo "kill cmd"
                kill_prof_cmd
            elif [ "${command_type}" = "perf" ]; then
                #echo "run perf trace cmd"
                run_prof_trace_cmd
            elif [ "${command_type}" = "ltrace" ] ; then
                #echo "run ltrace cmd"
                run_ltrace_cmd
            elif [ "${command_type}" = "iotop" ]; then
                #echo "run iotop cmd"
                run_iotop_cmd
            else
                printf "The value of the first parameter is incorrect, please enter the correct parameter, "
                printf "such as: set-sudoers, get-version, kill, perf, ltrace, iotop\n"
                exit 1
            fi
        }

        main "$@"
        ```

    3. After saving and exiting, run the following command to remove the write permission of the **msprof\_data\_collection.sh** file:

        ```sh
        chmod u-w msprof_data_collection.sh
        ```

    4. Ensure that other users do not have write permission on the **msprof\_data\_collection.sh** file:

        ```sh
        chmod o-w msprof_data_collection.sh
        ```

5. Run the following command to grant the installation user (**HwHiAiUser** is used as an example) the permission to run the perf, iotop, and ltrace tools.

    ```sh
    /usr/bin/msprof_data_collection.sh set-sudoers HwHiAiUser
    ```

    After the command is executed, the following output indicates that the execution is successful.

    ```sh
    The user permission have been configured successfully.You can find the configuration file /etc/sudoers.d/HwHiAiuser_profiling
    ```

    > [!NOTE] Note
    >**msprof\_data\_collection.sh** grants the user sudo permission, which poses a privilege escalation risk. Use it with caution. After the configuration and collection are complete, perform step 6 to remove the sudo permission.

6. For security purposes, after configuring the preceding permissions and completing the corresponding Profiling collection, clear the configuration.
    1. Check whether the **/etc/sudoers.d/\{ installation user name\}\_profiling** file exists. If it exists, delete the file.
    2. Check whether the **/etc/sudoers** file exists. If it exists:

        Open the **/etc/sudoers** file:

        ```sh
        chmod u+w /etc/sudoers
        vi /etc/sudoers
        ```

        Search for /usr/bin/msprof_data_collection.sh in the file and locate the rule line generated by this script in the following form:

        ```text
        {installation user name} ALL=(ALL:ALL) NOPASSWD:/usr/bin/msprof_data_collection.sh get-version perf,...,/usr/bin/msprof_data_collection.sh iotop {PID mode}
        ```

        When deleting this line, delete everything from {installation user name} at the beginning of the line to the end of the line. The multiple commands in this line are dynamically generated by the script based on perf, ltrace, iotop, the PID bit width, and /proc/sys/kernel/pid_max, and may differ in different environments. Do not delete only some of the commands. The Defaults env_reset line that immediately follows is an independent configuration line, not part of this rule, and should be retained together with other existing sudoers configurations.

        After saving the file, execute the following command to check the sudoers syntax:

        ```sh
        visudo -c
        ```

    3. Run the following command to revoke the write permission of the **/etc/sudoers** file:

        ```sh
        chmod u-w /etc/sudoers
        ```

    4. Run the following command to revoke the access permission of non-root users. The following uses 4, the perf security restriction level in the original environment, as an example.

       ```sh
        echo 4 > /proc/sys/kernel/perf_event_paranoid
       ```

## perf_event_paranoid Level and Adjustment Methods

`/proc/sys/kernel/perf_event_paranoid` is the perf security restriction level provided by the kernel. A smaller value means more permissive permissions. It determines not "whether perf can be used", but "the scope over which a non-root user can perform sampling".

**Table 1** Level description

|Value|Allowed Scope|Relationship with This Tool|
|--|--|--|
|-1|Almost no restriction, including kernel-mode sampling, raw tracepoint, and system-wide counting|Meets the requirement, but the scope is too broad and is not recommended|
|0|Allows system-wide counting (`pid=-1` and counting by CPU)|**CPU PMU counting requires this level**; the permission requirement of `--host-sys=osrt` depends on the perf/ltrace capability it calls. Configure it according to the permission description of the corresponding tool|
|1|Allows kernel-mode sampling of the process itself, and prohibits system-wide|PMU counting fails, and opening each counter returns insufficient permission; the default value on target models|
|2|Allows only user-mode sampling, and kernel-mode frames are invisible|PMU counting fails, and the call stack of `--host-sys=osrt` is incomplete|
|3|Basically prohibits unprivileged perf|PMU counting fails|

Host-side CPU PMU counting is collected in the manner of "one group of counters per online CPU", which counts the total of all processes on that core and belongs to the system-wide scope. Therefore, it requires level 0 or lower. At level 1 or 2, `perf_event_open` returns `EACCES`, and the collection log provides the following prompt:

```text
cpu0: no PMU event could be opened: cycles (permission denied: lower /proc/sys/kernel/perf_event_paranoid or grant CAP_PERFMON)
```

In this case, the collection does not generate incorrect data, but only outputs a data file containing only the header.

### Method 1: Temporary Adjustment (Recommended for Performance Tests)

```sh
# View the current value.
cat /proc/sys/kernel/perf_event_paranoid

# Adjust to 0.
sudo sysctl -w kernel.perf_event_paranoid=0

# Or use the equivalent form.
sudo sh -c 'echo 0 > /proc/sys/kernel/perf_event_paranoid'

# Restore the original value after collection (1 in this example).
sudo sysctl -w kernel.perf_event_paranoid=1
```

This method takes effect immediately and becomes invalid after restart.

### Method 2: Persistent Configuration

```sh
echo 'kernel.perf_event_paranoid = 0' | sudo tee /etc/sysctl.d/99-msprof-perf.conf
sudo sysctl --system
```

This method remains effective after restart, but it is a global release: any user on the machine can perform system-wide sampling on the entire machine. It is recommended to use it only in a dedicated performance test environment.

### Method 3: Authorize Only the Specified Program (Least Privilege)

Instead of modifying the global level, grant the `CAP_PERFMON` capability to the binary file:

Replace `<INSTALL_DIR>` with the installation directory of the CANN software package, for example, `/usr/local/Ascend/cann-<cann_version>`.

```sh
sudo setcap cap_perfmon+ep <INSTALL_DIR>/tools/profiler/bin/msprof
getcap <INSTALL_DIR>/tools/profiler/bin/msprof
```

Executing `getcap` should output `cap_perfmon=ep`. This method releases only the specified program and does not affect other users. Note that after the binary file is upgraded, replaced, or reinstalled, the capability is lost and needs to be granted again. When the kernel version is earlier than 5.8, `CAP_PERFMON` is not available, and only `cap_sys_admin+ep` can be used, whose permission scope is much broader and is not recommended.

### Constraints

- This level cannot be modified in a container: the `/proc/sys` of a container is usually read-only, and writing to it returns `Read-only file system`. It needs to be adjusted on the host, or the container needs to be started with `--privileged`.
- If the adjustment does not take effect, first confirm whether another `/etc/sysctl.d/` configuration file overrides this value; execute `sudo sysctl --system` and then run `cat` again to confirm.
- In a hardened environment, this value may be set to 2 or 3. Compare the actual value against Table 1 instead of only determining "whether it equals 1".
